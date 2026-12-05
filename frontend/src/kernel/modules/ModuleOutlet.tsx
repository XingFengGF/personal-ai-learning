/**
 * 模块挂载点 + 守卫。
 *
 * 每个私有模块路由树都长这样：
 *   { path: '<id>', element: <ModuleOutlet module={m} />, children: m.routes }
 *
 * 于是「鉴权 / space 校验 / 错误边界」对**所有**模块一次性生效，
 * 模块作者只写业务页面，完全不碰这几件事。
 */
import type { ReactElement } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';

import { useAuth } from '../auth/useAuth';
import type { FrontendModule } from './types';
import { ErrorBoundary } from '../ui/ErrorBoundary';
import { LoadingBlock } from '../ui/Loading';
import { SpaceRequired } from '../ui/SpaceRequired';

interface ModuleOutletProps {
  module: FrontendModule;
}

export function ModuleOutlet({ module }: ModuleOutletProps): ReactElement {
  const { status, currentSpaceId } = useAuth();
  const location = useLocation();

  const requiresAuth = module.requiresAuth !== false;
  const requiresSpace = module.requiresSpace !== false;

  if (requiresAuth && status === 'loading') {
    return <LoadingBlock label="正在校验登录状态…" />;
  }

  if (requiresAuth && status !== 'authenticated') {
    const next = `${location.pathname}${location.search}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }

  if (requiresSpace && !currentSpaceId) {
    return <SpaceRequired moduleTitle={module.title} />;
  }

  return (
    <ErrorBoundary
      title={`「${module.title}」渲染失败`}
      hint="这是模块内部错误，其他模块不受影响。可以重试，或先回到今日任务。"
      resetKey={location.pathname}
    >
      <Outlet />
    </ErrorBoundary>
  );
}