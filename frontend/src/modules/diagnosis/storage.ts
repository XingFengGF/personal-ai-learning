/**
 * 最近一次诊断会话的本地指针（纯前端便利功能，不参与任何业务判定）。
 *
 * 后端没有「列出我的诊断会话」的路由，如果不在本地记一下，用户关掉页面后就
 * 找不回进行中的会话（只能手动贴 session_id）。这里只存一个 id，读失败
 * （隐私模式 / 配额）一律当作没有，绝不影响诊断主流程。
 */
const LAST_SESSION_KEY = 'paigs.diagnosis.lastSessionId';

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function readLastSessionId(): string | null {
  const store = storage();
  if (!store) return null;
  try {
    const value = store.getItem(LAST_SESSION_KEY);
    return value && value.trim() ? value.trim() : null;
  } catch {
    return null;
  }
}

export function rememberLastSessionId(sessionId: string): void {
  const store = storage();
  if (!store) return;
  try {
    store.setItem(LAST_SESSION_KEY, sessionId);
  } catch {
    // 写不进去就算了：只影响「继续上次会话」的便利性。
  }
}

export function forgetLastSessionId(): void {
  const store = storage();
  if (!store) return;
  try {
    store.removeItem(LAST_SESSION_KEY);
  } catch {
    // 同上。
  }
}