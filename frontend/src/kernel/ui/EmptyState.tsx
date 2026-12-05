import type { ReactElement, ReactNode } from 'react';

interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
  /** 简短的 emoji / 图形占位。 */
  glyph?: string;
  compact?: boolean;
}

export function EmptyState({
  title,
  description,
  action,
  glyph = '🌱',
  compact = false,
}: EmptyStateProps): ReactElement {
  return (
    <div className={`empty-state${compact ? ' empty-state--compact' : ''}`} role="status">
      <span className="empty-state__glyph" aria-hidden="true">
        {glyph}
      </span>
      <p className="empty-state__title">{title}</p>
      {description ? <p className="empty-state__desc">{description}</p> : null}
      {action ? <div className="empty-state__action">{action}</div> : null}
    </div>
  );
}