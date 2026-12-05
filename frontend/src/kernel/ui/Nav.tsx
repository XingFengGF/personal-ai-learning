import type { ReactElement } from 'react';
import { NavLink } from 'react-router-dom';

import type { NavItem } from '../modules/types';

/** 内置图标集：导航只认 key，不引入图标库（控制体积与依赖）。 */
const ICON_PATHS: Record<string, string> = {
  dashboard: 'M3 13h8V3H3v10Zm10 8h8V3h-8v18ZM3 21h8v-6H3v6Z',
  book: 'M4 5a2 2 0 0 1 2-2h5v18H6a2 2 0 0 1-2-2V5Zm9-2h5a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-5V3Z',
  practice: 'M4 20h4l10-10-4-4L4 16v4Zm12.5-12.5 2-2a1.4 1.4 0 0 0 0-2l-1-1a1.4 1.4 0 0 0-2 0l-2 2 3 3Z',
  chart: 'M4 20V10h4v10H4Zm6 0V4h4v16h-4Zm6 0v-7h4v7h-4Z',
  grid: 'M4 4h7v7H4V4Zm9 0h7v7h-7V4ZM4 13h7v7H4v-7Zm9 0h7v7h-7v-7Z',
  spark: 'M12 2l1.9 6.1L20 10l-6.1 1.9L12 18l-1.9-6.1L4 10l6.1-1.9L12 2Z',
  default: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm0 3a7 7 0 1 1 0 14 7 7 0 0 1 0-14Z',
};

function ModuleIcon({ name }: { name: string | undefined }): ReactElement {
  const path = (name ? ICON_PATHS[name] : undefined) ?? ICON_PATHS['default'] ?? '';
  return (
    <svg className="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={path} fill="currentColor" />
    </svg>
  );
}

interface NavProps {
  items: readonly NavItem[];
  variant?: 'sidebar' | 'bottom';
  onNavigate?: () => void;
}

export function Nav({ items, variant = 'sidebar', onNavigate }: NavProps): ReactElement {
  return (
    <nav className={`nav nav--${variant}`} aria-label="主导航">
      {items.map((item) => (
        <NavLink
          key={item.id}
          to={item.to}
          className={({ isActive }) => `nav-link${isActive ? ' nav-link--active' : ''}`}
          onClick={onNavigate}
          title={item.title}
        >
          <ModuleIcon name={item.icon} />
          <span className="nav-link__label">{item.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}