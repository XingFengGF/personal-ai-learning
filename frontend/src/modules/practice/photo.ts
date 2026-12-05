/**
 * 拍题入口：把「拍照 / 从相册选图」变成一条图文材料，并**立刻提交解析**。
 *
 * 两步（缺一不可，见 ``backend/app/modules/ingestion/api.py``）：
 * 1. ``POST /ingestion/documents`` 落一条 ``source_documents``（**不入队**）；
 * 2. ``POST /ingestion/documents/{id}/parse``（202）才会 ``enqueue`` parse task、
 *    由后台 ``_advance`` 推进。只做第 1 步的话文档会永远停在 ``pending``，
 *    知识库里既没有正文也没有切片。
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
import { createIngestionDocument, submitDocumentParse } from './api';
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

/**
 * 解析提交的结果。
 *
 * - ``queued``：后端已建 parse task（202），后台会解析；
 * - ``failed``：图片已落库，但解析**没有**入队（网络 / 限流 / 接口未挂载等），
 *   此时文档停在 ``pending``，必须让用户知道，而不是假装「解析中」。
 */
export type PhotoParseResult =
  | { state: 'queued'; taskId: string; channel: string; status: string }
  | { state: 'failed'; message: string };

/** 一次拍题上传的完整结果：文档 + 解析提交结果。 */
export interface PhotoUploadResult {
  document: IngestionDocument;
  parse: PhotoParseResult;
}

/** 解析任务里「已完成」的状态值（不同通道命名不完全一致，统一按小写比对）。 */
const PARSE_DONE_STATUSES = new Set(['succeeded', 'success', 'completed', 'done', 'parsed']);

/** 上传成功后立刻提交解析；失败**不回滚**已上传的文档，只把原因带回界面。 */
async function enqueueParse(documentId: string): Promise<PhotoParseResult> {
  try {
    const task = await submitDocumentParse(documentId);
    return { state: 'queued', taskId: task.task_id, channel: task.channel, status: task.status };
  } catch (error) {
    return { state: 'failed', message: describePhotoParseError(error) };
  }
}

/** 上传过程中的进度回调（界面据此区分「上传中」和「提交解析中」）。 */
export interface PhotoUploadCallbacks {
  /** 文档已落库、即将提交解析时回调一次。 */
  onDocumentCreated?: (document: IngestionDocument) => void;
}

/** 把照片上传成图文材料，并接着提交解析任务（两步都成功才算「可去知识库查看」）。 */
export async function uploadPhoto(
  file: File,
  callbacks: PhotoUploadCallbacks = {},
): Promise<PhotoUploadResult> {
  const payload = await preparePhoto(file);
  const document = await createIngestionDocument({
    name: payload.name,
    mime: payload.mime,
    content_base64: payload.content_base64,
    metadata: {
      source: 'practice_photo',
      original_size_bytes: payload.sizeBytes,
      captured_at: new Date().toISOString(),
    },
  });
  callbacks.onDocumentCreated?.(document);
  const parse = await enqueueParse(document.id);
  return { document, parse };
}

/** 解析提交失败的用户可读文案（与上传失败的文案分开，避免「图片没传上去」的误解）。 */
export function describePhotoParseError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      return error.rateLimitMessage ?? '请求过于频繁，解析任务没有入队，请稍后重试。';
    }
    if (error.status === 0) {
      return '网络中断，解析任务没有入队（图片已保存到知识库）。联网后可到知识库手动重新解析。';
    }
    if (error.status === 401 || error.status === 403) {
      return '登录状态已失效，解析任务没有入队（图片已保存到知识库）。重新登录后可到知识库手动解析。';
    }
    if (error.status === 404) {
      return `后端没有接受这次解析请求（HTTP 404 ${error.code}）：图片已保存，但解析未入队。可能是解析接口未挂载或该文档不在当前 space。`;
    }
    return error.displayMessage;
  }
  if (error instanceof Error && error.message) return error.message;
  return '解析任务提交失败，图片已保存到知识库。';
}

/** 拍题结果的提示文案与 tone（供 toast / 内联状态使用）。 */
export interface PhotoParseFeedback {
  tone: 'success' | 'info' | 'error';
  message: string;
}

/** 把解析结果翻成一句人话：成功 / 排队中 / 失败三种文案。 */
export function describePhotoParseFeedback(
  result: PhotoParseResult,
  document: IngestionDocument,
): PhotoParseFeedback {
  const reusedNote = document.reused ? '（按 sha256 命中去重，未重复落库）' : '';
  if (result.state === 'failed') {
    return {
      tone: 'error',
      message: `图片已上传${reusedNote}，但解析任务没有入队：${result.message}`,
    };
  }
  if (PARSE_DONE_STATUSES.has(result.status.toLowerCase())) {
    return {
      tone: 'success',
      message: `已上传${reusedNote}，解析已完成，可在知识库查看。`,
    };
  }
  return {
    tone: 'info',
    message: `已上传${reusedNote}，解析任务已排队（${result.channel}，任务 ${result.taskId}），完成后可在知识库查看。`,
  };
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