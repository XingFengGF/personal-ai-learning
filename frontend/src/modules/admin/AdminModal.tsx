/** 模块内弹窗（与 planning 的写法一致，但不跨模块 import，样式自带）。 */
import { useEffect } from 'react';
import type { ReactElement, ReactNode } from 'react';

interface AdminModalProps {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  footer: ReactNode;
}

export function AdminModal({
  title,
  subtitle,
  onClose,
  children,
  footer,
}: AdminModalProps): ReactElement {
  useEffect(() => {
    const handler = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [onClose]);

  return (
    <div
      className="admin-modal"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="admin-modal__card" role="dialog" aria-modal="true" aria-label={title}>
        <div className="admin-modal__head">
          <div className="admin-modal__heading">
            <h2 className="admin-modal__title">{title}</h2>
            {subtitle ? <p className="admin-modal__subtitle">{subtitle}</p> : null}
          </div>
          <button type="button" className="admin-modal__close" onClick={onClose} aria-label="关闭">
            ×
          </button>
        </div>
        <div className="admin-modal__body">{children}</div>
        <div className="admin-modal__foot">{footer}</div>
      </div>
    </div>
  );
}