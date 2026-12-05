/**
 * practice 模块的离线和同步编排。
 *
 * 三件事：
 * 1. :func:`submitAttemptCompat` —— 作答提交，兼容「后端 ``AttemptCreate`` 还不接受
 *    ``expected_duration_ms``」的现状（422 字段级错误命中时剥离该字段重放一次）。
 *    线上提交与离线重放共用它，保证两条路径行为一致。
 * 2. :func:`useOfflineSync` —— 页面加载 / ``online`` 事件 / space 就绪时触发重放，
 *    并把「在线状态 / 待同步条数 / 同步中 / 最近同步时间」暴露给状态条。
 * 3. 队列错误的用户可读文案。
 *
 * 为什么 flush 只挂在练习页：应用壳（``App.tsx`` / ``Layout.tsx``）不在本次改动范围，
 * 因此重放时机限定为「练习页挂着的时候」（进入练习页、网络恢复、手动点「立即同步」）。
 * 后续把 :func:`useOfflineSync` 提到壳层即可获得全局重放，接口不用改。
 */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';

import { ApiError } from '../../kernel/api/client';
import type { AttemptEvent } from '../../kernel/api/types';
import {
  flush,
  getQueueSnapshot,
  isOfflineError,
  refreshPendingCount,
  subscribeQueue,
} from '../../kernel/offline/queue';
import type { QueuedAttemptPayload } from '../../kernel/offline/queue';
import { submitAttempt } from './api';

/**
 * ``POST /attempts``，兼容后端尚未接受 ``expected_duration_ms`` 的现状。
 *
 * ``backend/app/modules/attempts/schemas.py`` 的 ``AttemptCreate`` 是 ``extra="forbid"``
 * 且没有这个字段，直接带上会被 422 拒绝（``extra_forbidden``）。这里只在 **字段级 422**
 * 命中该字段时去掉它重放一次（第一次没入账，幂等键也不受影响）；后端补齐契约后这条回退
 * 自然不再触发。离线重放走的也是这个函数，所以队列里可以放心保留完整 payload。
 */
export async function submitAttemptCompat(
  payload: QueuedAttemptPayload,
): Promise<AttemptEvent> {
  try {
    return await submitAttempt(payload);
  } catch (error) {
    const rejectsField =
      error instanceof ApiError &&
      error.status === 422 &&
      error.fieldIssues.some((issue) => issue.loc.includes('expected_duration_ms'));
    if (!rejectsField) throw error;
    const { expected_duration_ms: _dropped, ...legacy } = payload;
    return submitAttempt(legacy);
  }
}

/** 队列错误的一句话文案（给 toast / 卡片用）。 */
export function describeQueueError(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return String(error);
}

/** 判断一次提交失败是否应当转存离线队列（网络错误 / 超时 / 断网）。 */
export function shouldQueueOffline(error: unknown): boolean {
  if (isOfflineError(error)) return true;
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return true;
  return error instanceof TypeError;
}

export interface OfflineSyncState {
  /** ``navigator.onLine`` 的实时值。 */
  online: boolean;
  /** 待同步条数（含被服务端拒绝的）。 */
  pending: number;
  /** 其中被服务端拒绝、需人工处理的条数。 */
  blocked: number;
  /** 当前环境是否支持 IndexedDB。 */
  supported: boolean;
  syncing: boolean;
  /** 最近一次成功重放的时间戳；从未成功为 ``null``。 */
  lastSyncedAt: number | null;
  /** 最近一次重放的失败摘要。 */
  lastError: string | null;
  /** 手动触发一次重放（状态条的「立即同步」）。 */
  syncNow: () => void;
}

/**
 * 把离线队列接到 React：
 * - 挂载时统计一次待同步数（刷新页面后状态条立刻正确）；
 * - 在线 + 有 space + 有待同步时自动重放（含首次挂载与 ``online`` 事件）；
 * - 返回 ``syncNow`` 供手动重试。
 */
export function useOfflineSync(
  spaceId: string | null,
  userId: string | null = null,
): OfflineSyncState {
  const [online, setOnline] = useState<boolean>(() =>
    typeof navigator === 'undefined' ? true : navigator.onLine,
  );
  const [syncing, setSyncing] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<number | null>(null);
  const [lastError, setLastError] = useState<string | null>(null);

  const queueSnapshot = useSyncExternalStore(
    subscribeQueue,
    getQueueSnapshot,
    getQueueSnapshot,
  );

  const spaceIdRef = useRef(spaceId);
  spaceIdRef.current = spaceId;

  const userIdRef = useRef(userId);
  userIdRef.current = userId;

  const syncingRef = useRef(false);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const goOnline = (): void => setOnline(true);
    const goOffline = (): void => setOnline(false);
    window.addEventListener('online', goOnline);
    window.addEventListener('offline', goOffline);
    return () => {
      window.removeEventListener('online', goOnline);
      window.removeEventListener('offline', goOffline);
    };
  }, []);

  // 页面加载：先把本地待同步数读出来（离线打开页面也能看到「待同步 n 条」）。
  useEffect(() => {
    void refreshPendingCount();
  }, []);

  const runSync = useCallback(async (force = false): Promise<void> => {
    if (typeof navigator !== 'undefined' && !navigator.onLine) return;
    if (!spaceIdRef.current) return;
    if (syncingRef.current) return;
    syncingRef.current = true;
    setSyncing(true);
    setLastError(null);
    try {
      const result = await flush(submitAttemptCompat, {
        spaceId: spaceIdRef.current,
        userId: userIdRef.current,
        // 手动「立即同步」连 blocked 记录一起重试；自动同步只重放暂时性失败的。
        includeBlocked: force,
      });
      if (result.synced > 0) setLastSyncedAt(Date.now());
      const firstError = result.errors[0];
      if (firstError) setLastError(firstError);
    } catch (error) {
      setLastError(describeQueueError(error));
    } finally {
      syncingRef.current = false;
      setSyncing(false);
    }
  }, []);

  // 首次联网 / 网络恢复 / space 就绪 / 待同步数变化时重放。
  // 成功后 pending 归零，effect 不会再触发，避免空转。
  useEffect(() => {
    if (!online || !spaceId) return;
    if (queueSnapshot.pending <= 0) return;
    void runSync(false);
  }, [online, spaceId, queueSnapshot.pending, runSync]);

  const syncNow = useCallback((): void => {
    void runSync(true);
  }, [runSync]);

  return {
    online,
    pending: queueSnapshot.pending,
    blocked: queueSnapshot.blocked,
    supported: queueSnapshot.supported,
    syncing,
    lastSyncedAt,
    lastError,
    syncNow,
  };
}

/** 让调用方（例如离线保存成功后）显式刷新一次计数。 */
export { refreshPendingCount };