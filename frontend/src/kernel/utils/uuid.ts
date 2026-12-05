/**
 * UUID 校验 / 生成（kernel 级纯前端工具）。
 *
 * 放在 kernel 而不是某个 feature 模块里：auth 的开发者登录与 practice 的手填
 * ``question_id`` 都需要它，而 feature 模块之间约定不互相 import。
 */

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** 后端路径参数 / 请求体里的 UUID 都是 8-4-4-4-12；不合法时先在前端拦掉，避免 422。 */
export function isUuid(value: string): boolean {
  return UUID_RE.test(value.trim());
}

export function createUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  // 旧浏览器兜底（非密码学用途，仅本地联调）。
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === 'x' ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}