/**
 * 拍题入口：把「拍照 / 从相册选图」变成 ``POST /ingestion/documents`` 的一条图文材料。
 *
 * 只做系统相机/相册（``<input type="file" accept="image/*" capture="environment">``），
 * 不做 ``getUserMedia`` 实时预览：手机浏览器里 ``capture`` 已经能直接调起后置相机，
 * 桌面端会退化成文件选择框，且不给「摄像头权限被拒」这类额外失败面。
 *
 * 约束与后端逐条对齐（``backend/app/modules/ingestion/upload.py``）：
 * - ``parse_upload.mime_whitelist`` 默认只有 ``image/jpeg`` / ``image/png``；
 * - ``parse_upload.max_bytes`` 默认 20 MB，超出返回 413 ``content_too_large``；
 * - 不支持的二进制类型返回 422 ``unsupported_mime``；
 * - ``content_base64`` 必须是**纯 base64**（去掉 ``data:*;base64,`` 前缀）。
 *
 * 注意：图片不走离线作答队列（base64 体积大、IndexedDB 放不下也不该放），
 * 离线时直接提示「拍照上传需要联网」。
 */
import { ApiError } from '../../kernel/api/client';
import { createIngestionDocument } from './api';
import type { IngestionDocument } from './api';

/** 与后端 ``DEFAULT_MAX_UPLOAD_BYTES`` 对齐：20 MB。 */
export const PHOTO_MAX_BYTES = 20 * 1024 * 1024;

/** 后端二进制白名单（``DEFAULT_PARSE_UPLOAD["mime_whitelist"]``）。 */
export const PHOTO_MIME_WHITELIST = ['image/jpeg', 'image/png'] as const;

/** ``<input accept>``：相机/相册通吃。 */
export const PHOTO_ACCEPT = 'image/*';

/** 单张图片的选择结果（已读完 base64）。 */
export interface PhotoPayload {
  name: string;
  mime: string;
  content_base64: string;
  sizeBytes: number;
}

/** 前端可判定的拍题错误（不依赖后端返回）。 */
export class PhotoUploadError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'PhotoUploadError';
    Object.setPrototypeOf(this, PhotoUploadError.prototype);
  }
}

function normalizeMime(raw: string | undefined, name: string): string {
  const value = (raw ?? '').split(';', 1)[0]?.trim().toLowerCase() ?? '';
  if (value) return value;
  const lower = name.toLowerCase();
  if (lower.endsWith('.png')) return 'image/png';
  if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return 'image/jpeg';
  return 'application/octet-stream';
}

/** 浏览器给 ``image/jpg`` 这类非标准写法做归一。 */
function canonicalMime(mime: string): string {
  return mime === 'image/jpg' ? 'image/jpeg' : mime;
}

/** ``FileReader.readAsDataURL`` → 纯 base64（去掉 data URL 前缀）。 */
function readFileAsBase64(file: File): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = reader.result;
      if (typeof result !== 'string') {
        reject(new PhotoUploadError('读取图片失败：浏览器没有返回文件内容'));
        return;
      }
      const comma = result.indexOf(',');
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => {
      reject(new PhotoUploadError(`读取图片失败：${reader.error?.message ?? '未知错误'}`));
    };
    reader.readAsDataURL(file);
  });
}

function defaultPhotoName(file: File): string {
  const rawName = (file.name ?? '').trim();
  const stamp = new Date();
  const pad = (value: number): string => String(value).padStart(2, '0');
  const suffix = stamp.getFullYear().toString() +
    pad(stamp.getMonth() + 1) +
    pad(stamp.getDate()) +
    '-' +
    pad(stamp.getHours()) +
    pad(stamp.getMinutes()) +
    pad(stamp.getSeconds());
  const extension = canonicalMime(normalizeMime(file.type, rawName)) === 'image/png' ? '.png' : '.jpg';
  const fallback = `拍照-${suffix}${extension}`;
  if (!rawName) return fallback;
  // 后端 name 上限 512；超长文件名截断，别让 422 挡住一张好照片。
  return rawName.length <= 512 ? rawName : `${rawName.slice(0, 490)}${extension}`;
}

/**
 * 校验并读取一张图片，返回可直接提交的 base64 载荷。
 *
 * 校验顺序：体积 → 类型 → 读取。体积/类型问题在本地就拦掉，避免用户等一次
 * 大 body 上传后才看到 413 / 422。
 */
export async function preparePhoto(file: File): Promise<PhotoPayload> {
  if (file.size <= 0) {
    throw new PhotoUploadError('图片是空文件，请重新拍照或选择图片');
  }
  if (file.size > PHOTO_MAX_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    throw new PhotoUploadError(
      `图片 ${sizeMb} MB，超过后端上限 20 MB（HTTP 413 content_too_large），请压缩或裁剪后再传`,
    );
  }

  const mime = canonicalMime(normalizeMime(file.type, file.name));
  if (!(PHOTO_MIME_WHITELIST as readonly string[]).includes(mime)) {
    throw new PhotoUploadError(
      `不支持该图片格式（${mime}）：后端只接受 JPEG / PNG（HTTP 422 unsupported_mime）。` +
        'iPhone 的 HEIC 请在「设置 → 相机 → 格式」里改为「兼容性最佳」后重拍。',
    );
  }

  const contentBase64 = await readFileAsBase64(file);
  if (!contentBase64) {
    throw new PhotoUploadError('读取图片失败：内容为空');
  }

  return {
    name: defaultPhotoName(file),
    mime,
    content_base64: contentBase64,
    sizeBytes: file.size,
  };
}

/** 把照片上传成图文材料（创建 ``source_documents`` 记录，解析任务由知识库侧发起）。 */
export async function uploadPhoto(file: File): Promise<IngestionDocument> {
  const payload = await preparePhoto(file);
  return createIngestionDocument({
    name: payload.name,
    mime: payload.mime,
    content_base64: payload.content_base64,
    metadata: {
      source: 'practice_photo',
      original_size_bytes: payload.sizeBytes,
      captured_at: new Date().toISOString(),
    },
  });
}

/**
 * 拍题失败的文案：把 413 / 422 / 网络 / 401 这些「用户其实能处理」的错误分开说，
 * 其余交给统一客户端的中文错误信息。
 */
export function describePhotoUploadError(error: unknown): string {
  if (error instanceof PhotoUploadError) return error.message;
  if (error instanceof ApiError) {
    if (error.status === 413 || error.code === 'content_too_large') {
      return '图片太大：后端上限 20 MB（HTTP 413 content_too_large），请压缩后重试。';
    }
    if (error.status === 422 && error.code === 'unsupported_mime') {
      return '后端不接受该图片格式（HTTP 422 unsupported_mime）：只支持 JPEG / PNG，请转成 JPG 后重传。';
    }
    if (error.status === 0) {
      return '网络不可用，图片没有上传。拍照上传需要联网，联网后再试一次。';
    }
    if (error.status === 401) {
      return '登录已过期（HTTP 401），请重新登录后再拍照上传。';
    }
    return error.displayMessage;
  }
  if (error instanceof Error && error.message) return error.message;
  return '拍照上传失败，请稍后重试。';
}