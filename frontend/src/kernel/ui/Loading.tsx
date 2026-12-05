import type { ReactElement } from 'react';

export function Spinner({ label }: { label?: string }): ReactElement {
  return (
    <span className="spinner" role="progressbar" aria-label={label ?? '加载中'} aria-busy="true">
      <span className="spinner__dot" />
      <span className="spinner__dot" />
      <span className="spinner__dot" />
    </span>
  );
}

/** 整块加载占位：卡片骨架 + 文案，避免布局跳动。 */
export function LoadingBlock({ label = '加载中…' }: { label?: string }): ReactElement {
  return (
    <div className="loading-block" aria-busy="true">
      <Spinner label={label} />
      <span className="loading-block__label">{label}</span>
    </div>
  );
}