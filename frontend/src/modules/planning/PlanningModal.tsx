import type { ReactElement, ReactNode } from 'react';
import { useEffect } from 'react';

interface PlanningModalProps {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  footer: ReactNode;
}

/**
 * 模块内通用弹窗（不引 UI 框架）。
 *
 * - 点遮罩、点 ×、按 Esc 都关闭；
 * - ``role="dialog" aria-modal="true"``，标题即无障碍名。
 */
export function PlanningModal({
  title,
  subtitle,
  onClose,
  children,
  footer,
}: PlanningModalProps): ReactElement {
  useEffect(() => {
    const handler = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [onClose]);

  return (
    <div
      className="pl-modal"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="pl-modal__card" role="dialog" aria-modal="true" aria-label={title}>
        <div className="pl-modal__head">
          <div className="pl-modal__heading">
            <h2 className="pl-modal__title">{title}</h2>
            {subtitle ? <p className="pl-modal__subtitle">{subtitle}</p> : null}
          </div>
          <button type="button" className="pl-modal__close" onClick={onClose} aria-label="关闭">
            ×
          </button>
        </div>
        <div className="pl-modal__body">{children}</div>
        <div className="pl-modal__foot">{footer}</div>
      </div>
    </div>
  );
}