/**
 * 练习页顶部状态条：离线 / 待同步 n 条。
 *
 * 只在「离线」或「有未同步作答」时出现，平时不占地方：
 * - 离线（或 IndexedDB 不可用时仍可离线作答吗？不支持时提示无法离线保存）；
 * - 待同步 n 条 + 立即同步；
 * - 其中 m 条被服务端拒绝（422/401 等）→ 需要人工处理，不再自动重试。
 */
import type { ReactElement } from 'react';

function formatClock(timestamp: number): string {
  return new Date(timestamp).toLocaleTimeString('zh-CN', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
  });
}

export interface OfflineStatusBarProps {
  online: boolean;
  pending: number;
  blocked: number;
  supported: boolean;
  syncing: boolean;
  lastSyncedAt: number | null;
  lastError: string | null;
  onSync: () => void;
}

export function OfflineStatusBar({
  online,
  pending,
  blocked,
  supported,
  syncing,
  lastSyncedAt,
  lastError,
  onSync,
}: OfflineStatusBarProps): ReactElement | null {
  // 在线且没有待同步：不渲染，避免天天占一条横幅。
  if (online && pending === 0) return null;

  return (
    <div
      className={`practice-offline-bar${online ? ' practice-offline-bar--pending' : ' practice-offline-bar--offline'}`}
      role="status"
      aria-live="polite"
    >
      <span className="practice-offline-bar__dot" aria-hidden="true" />
      <span className="practice-offline-bar__text">
        {online ? (
          <>
            在线 · <strong>待同步 {pending} 条</strong> 作答
          </>
        ) : (
          <>
            离线模式：作答会先保存到本机，<strong>待同步 {pending} 条</strong>
          </>
        )}
        {!supported ? '（本机不支持 IndexedDB，离线作答无法保存）' : null}
      </span>

      {blocked > 0 ? (
        <span className="practice-offline-bar__blocked" title="服务端拒绝（如 401/422），自动重试不会成功">
          其中 {blocked} 条被服务端拒绝，需人工处理
        </span>
      ) : null}

      {lastError ? (
        <span className="practice-offline-bar__error" title={lastError}>
          最近失败：{lastError}
        </span>
      ) : null}

      {lastSyncedAt !== null ? (
        <span className="practice-offline-bar__meta">
          上次同步 {formatClock(lastSyncedAt)}
        </span>
      ) : null}

      {online && pending > 0 ? (
        <button
          type="button"
          className="btn btn--ghost btn--sm practice-offline-bar__action"
          onClick={onSync}
          disabled={syncing}
        >
          {syncing ? '同步中…' : '立即同步'}
        </button>
      ) : !online ? (
        <span className="practice-offline-bar__meta">联网后自动重放</span>
      ) : null}
    </div>
  );
}