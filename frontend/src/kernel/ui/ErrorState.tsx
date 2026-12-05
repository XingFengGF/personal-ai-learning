import type { ReactElement } from 'react';

import { formatFieldLoc } from '../api/client';
import type { ApiError } from '../api/client';

interface ErrorStateProps {
  error: ApiError | null;
  title?: string;
  onRetry?: () => void;
  /** 额外的排障提示（例如「后端未启动」）。 */
  hint?: string;
}

export function ErrorState({ error, title, onRetry, hint }: ErrorStateProps): ReactElement {
  const message = error?.message ?? '未知错误';
  const code = error?.code;
  const status = error?.status;
  // 后端 422 把字段级错误放在 details.errors[]；摊平后逐条展示，避免只看到 code。
  const issues = error?.fieldIssues ?? [];

  return (
    <div className="error-state" role="alert">
      <span className="error-state__glyph" aria-hidden="true">
        ⚠️
      </span>
      <div className="error-state__body">
        <p className="error-state__title">{title ?? '加载失败'}</p>
        <p className="error-state__message">{message}</p>
        <p className="error-state__meta">
          {status ? <span>HTTP {status}</span> : null}
          {code ? <code>{code}</code> : null}
          {error?.requestId ? <span title="后端请求 ID，便于查日志">req {error.requestId}</span> : null}
        </p>
        {issues.length > 0 ? (
          <ul className="error-state__issues">
            {issues.slice(0, 6).map((issue, index) => (
              <li key={`${formatFieldLoc(issue.loc)}-${index}`}>
                <code>{formatFieldLoc(issue.loc)}</code> {issue.message}
              </li>
            ))}
          </ul>
        ) : null}
        {hint ? <p className="error-state__hint">{hint}</p> : null}
      </div>
      {onRetry ? (
        <button type="button" className="btn btn--ghost" onClick={onRetry}>
          重试
        </button>
      ) : null}
    </div>
  );
}