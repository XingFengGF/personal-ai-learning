/**
 * 管理页的统一权限闸门。
 *
 * 角色来源是 `GET /identity/auth/me` 的 `user.platform_role`——kernel 的
 * ``AuthProvider`` 已在启动/登录时拉过该接口并缓存在 ``useAuth().user`` 里，
 * 本模块直接消费，不再重复请求。
 *
 * 后端所有管理写接口还会各自再判一次（``is_admin`` / ``require_platform_admin``），
 * 前端闸门只是避免「点了必 403」的糟糕体验，不承担安全职责。
 */
import type { ReactElement, ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { platformRoleLabel, spaceRoleLabel } from './format';

export function AdminGate({ children }: { children: ReactNode }): ReactElement {
  const { status, user, role } = useAuth();

  if (status === 'loading') {
    return (
      <div className="page">
        <LoadingBlock label="正在校验管理员权限…" />
      </div>
    );
  }

  const platformRole = user?.platform_role ?? null;

  if (platformRole !== 'admin') {
    return (
      <div className="page">
        <header className="page__header">
          <div>
            <h1 className="page__title">管理</h1>
            <p className="page__subtitle">平台管理员控制台：贡献审核、空间与成员、待确认事项。</p>
          </div>
        </header>

        <section className="card admin-gate" role="alert">
          <span className="admin-gate__glyph" aria-hidden="true">
            🔒
          </span>
          <h2 className="admin-gate__title">需要管理员</h2>
          <p className="admin-gate__text">
            该模块只对平台管理员开放。当前账号的 <code>platform_role</code> 是{' '}
            <code>{platformRole ?? '未知'}</code>（{platformRoleLabel(platformRole)}），
            当前空间角色是 <code>{role ?? '未知'}</code>（{spaceRoleLabel(role)}）。
          </p>
          <p className="admin-gate__hint">
            角色来自 <code>GET /identity/auth/me</code> 的 <code>user.platform_role</code>，
            需要后端把该账号提升为 <code>admin</code>。若刚刚调整过，请刷新页面或重新登录。
          </p>
          <div className="row">
            <Link to="/" className="btn btn--primary">
              返回首页
            </Link>
            <Link to="/questions" className="btn btn--ghost">
              去题库
            </Link>
          </div>
        </section>
      </div>
    );
  }

  return <>{children}</>;
}