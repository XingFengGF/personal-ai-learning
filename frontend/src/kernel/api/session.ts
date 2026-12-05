/**
 * 会话存储（localStorage）+ 401 广播。
 *
 * 这一层**不依赖 React**：``client.ts`` 与 ``AuthProvider`` 都读它，从而避免
 * 「client → provider → client」的循环依赖。React 侧只关心状态与导航，
 * 令牌的读写与刷新重试全部沉在这里。
 */
import type { TokenPair } from './types';

const STORAGE_KEY = 'paigs.session.v1';

export interface DevIdentity {
  userId: string;
  spaceId: string | null;
  role: string;
}

export interface StoredSession {
  accessToken: string | null;
  refreshToken: string | null;
  /** 毫秒时间戳；未知为 null。 */
  expiresAt: number | null;
  /** 开发模式身份（写 X-User-Id / X-Space-Id / X-Role）。与 token 互斥。 */
  dev: DevIdentity | null;
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    // 隐私模式 / 禁用存储：退化为「内存不可用」，会话不持久化但页面仍可跑。
    return null;
  }
}

let cached: StoredSession | null | undefined;

function parse(raw: string | null): StoredSession | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) return null;
    const record = parsed as Record<string, unknown>;
    const accessToken = typeof record['accessToken'] === 'string' ? record['accessToken'] : null;
    const refreshToken =
      typeof record['refreshToken'] === 'string' ? record['refreshToken'] : null;
    const expiresAt = typeof record['expiresAt'] === 'number' ? record['expiresAt'] : null;
    let dev: DevIdentity | null = null;
    const rawDev = record['dev'];
    if (typeof rawDev === 'object' && rawDev !== null) {
      const devRecord = rawDev as Record<string, unknown>;
      if (typeof devRecord['userId'] === 'string') {
        dev = {
          userId: devRecord['userId'],
          spaceId: typeof devRecord['spaceId'] === 'string' ? devRecord['spaceId'] : null,
          role: typeof devRecord['role'] === 'string' ? devRecord['role'] : 'member',
        };
      }
    }
    if (!accessToken && !dev) return null;
    return { accessToken, refreshToken, expiresAt, dev };
  } catch {
    return null;
  }
}

export function getSession(): StoredSession | null {
  if (cached !== undefined) return cached;
  const store = storage();
  cached = parse(store ? store.getItem(STORAGE_KEY) : null);
  return cached;
}

function write(next: StoredSession | null): void {
  cached = next;
  const store = storage();
  if (!store) return;
  try {
    if (next === null) store.removeItem(STORAGE_KEY);
    else store.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // 配额满 / 被禁用：忽略，内存态仍然有效。
  }
}

export function setTokens(tokens: TokenPair): void {
  const expiresAt =
    typeof tokens.expires_in === 'number' && Number.isFinite(tokens.expires_in)
      ? Date.now() + tokens.expires_in * 1000
      : null;
  write({
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
    expiresAt,
    dev: null,
  });
}

export function setDevIdentity(dev: DevIdentity): void {
  write({ accessToken: null, refreshToken: null, expiresAt: null, dev });
}

export function clearSession(): void {
  write(null);
}

/** 令牌是否即将过期（提前 30 秒刷新，避免请求正好卡在过期点）。 */
export function isAccessTokenExpiring(session: StoredSession | null): boolean {
  if (!session?.accessToken) return false;
  if (session.expiresAt === null) return false;
  return session.expiresAt - Date.now() < 30_000;
}

const unauthorizedListeners = new Set<() => void>();

/** 订阅「刷新失败、会话已失效」。返回取消订阅函数。 */
export function subscribeUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

/** 会话失效广播：client 在 refresh 失败后调用，AuthProvider 负责跳登录。 */
export function notifyUnauthorized(): void {
  clearSession();
  for (const listener of unauthorizedListeners) {
    try {
      listener();
    } catch {
      // 单个监听器异常不得影响其他监听器。
    }
  }
}