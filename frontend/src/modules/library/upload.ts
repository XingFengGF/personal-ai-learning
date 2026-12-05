/**
 * 上传相关的前端约束与转换。
 *
 * 后端本地解析通道（``text_passthrough``）只读文本源，见
 * ``backend/app/adapters/parse/base.py:is_text_source``：``text/*``、
 * json/xml/yaml/markdown，以及 .txt/.md/.rst/.csv/.json/.yaml/.tex/.log 后缀。
 * 二进制（PDF/Word/图片）需要外部解析通道，当前默认未启用，因此前端先拦掉，
 * 避免用户上传后必然拿到 ``provider_disabled``。
 */

/** 前端上限：超过就不读文件、不发请求（``content_base64`` 会撑大请求体）。 */
export const MAX_UPLOAD_BYTES = 2 * 1024 * 1024;

export const TEXT_FILE_EXTENSIONS = [
  '.txt',
  '.md',
  '.markdown',
  '.rst',
  '.csv',
  '.json',
  '.yaml',
  '.yml',
  '.tex',
  '.log',
] as const;

const TEXT_MIME_TYPES = new Set([
  'application/json',
  'application/xml',
  'application/x-yaml',
  'application/yaml',
  'application/markdown',
]);

/** 与后端 ``is_text_source`` 对齐的宽松判断（mime 或后缀命中其一即可）。 */
export function isSupportedTextFile(file: File): boolean {
  const mime = (file.type || '').toLowerCase();
  if (mime.startsWith('text/') || TEXT_MIME_TYPES.has(mime)) return true;
  const name = file.name.toLowerCase();
  return TEXT_FILE_EXTENSIONS.some((extension) => name.endsWith(extension));
}

/**
 * UTF-8 安全的 base64（``btoa`` 只接受 Latin-1，直接塞中文会抛
 * ``InvalidCharacterError``）。分块编码，避免大文本触发调用栈上限。
 */
export function textToBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  const chunkSize = 0x8000;
  let binary = '';
  for (let index = 0; index < bytes.length; index += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize));
  }
  return btoa(binary);
}

/** ``FileReader.readAsDataURL`` → 去掉 ``data:*;base64,`` 前缀，返回纯 base64。 */
export function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = reader.result;
      if (typeof result !== 'string') {
        reject(new Error('FileReader 未返回字符串内容'));
        return;
      }
      const comma = result.indexOf(',');
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => {
      reject(reader.error ?? new Error('读取文件失败'));
    };
    reader.readAsDataURL(file);
  });
}

/** 粘贴文本的默认文件名（后端 name 必填，最长 512）。 */
export function defaultPasteName(now: Date = new Date()): string {
  const pad = (value: number): string => String(value).padStart(2, '0');
  const stamp = [
    now.getFullYear(),
    pad(now.getMonth() + 1),
    pad(now.getDate()),
  ].join('');
  const time = [pad(now.getHours()), pad(now.getMinutes()), pad(now.getSeconds())].join('');
  return `粘贴文本-${stamp}-${time}.md`;
}