/**
 * 应用入口：两层 Provider + 由 registry 生成的路由树。
 *
 * 这里**没有**任何具体模块的名字。新增 ``src/modules/<id>/`` 后：
 *   - 私有模块自动挂到 ``/<id>/*``（套 Layout + 鉴权 + space 守卫 + 错误边界）；
 *   - ``requiresAuth: false`` 的公共模块自动挂到根路径且不套 Layout；
 *   - 导航由 ``registry.navItems`` 生成。
 */
import { useMemo } from 'react';
import type { ReactElement } from 'react';
import {
  createBrowserRouter,
  Navigate,
  Outlet,
  RouterProvider,
} from 'react-router-dom';
import type { RouteObject } from 'react-router-dom';

import { AuthProvider } from './kernel/auth/AuthProvider';
import { useAuth } from './kernel/auth/useAuth';
import { ModuleOutlet } from './kernel/modules/ModuleOutlet';
import { ModuleRegistryError, registry } from './kernel/modules/registry';
import { ErrorBoundary } from './kernel/ui/ErrorBoundary';
import { AppLayout } from './kernel/ui/Layout';
import { LoadingBlock } from './kernel/ui/Loading';
import { NotFoundPage } from './kernel/ui/NotFoundPage';
import { ToastProvider } from './kernel/ui/Toast';

function RootProviders(): ReactElement {
  return (
    <ToastProvider>
      <AuthProvider>
        <Outlet />
      </AuthProvider>
    </ToastProvider>
  );
}

/** ``/`` 的去向：第一个带导航的模块；没有模块时退到公共路由。 */
function HomeRedirect(): ReactElement {
  const { status } = useAuth();
  if (status === 'loading') return <LoadingBlock label="正在恢复会话…" />;
  return <Navigate to={registry.homePath} replace />;
}

/**
 * 开发模式下，非法/重复的模块清单在这里「炸给 ErrorBoundary 看」。
 * 放在渲染期抛出（而不是 import 期），页面才不会白屏。
 */
function ManifestGuard({ children }: { children: ReactElement }): ReactElement {
  if (registry.fatalIssues.length > 0) {
    throw new ModuleRegistryError(registry.fatalIssues);
  }
  return children;
}

function buildRouteTree(): RouteObject[] {
  const privateModules = registry.modules.filter((module) => module.requiresAuth !== false);
  const publicModules = registry.modules.filter((module) => module.requiresAuth === false);

  const privateRoutes: RouteObject[] = privateModules.map((module) => ({
    path: module.id,
    element: <ModuleOutlet module={module} />,
    children: module.routes,
  }));

  // 公共路由挂根路径；``index`` 路由交给 HomeRedirect，避免两个 ``/`` 抢匹配。
  const publicRoutes: RouteObject[] = publicModules.flatMap((module) =>
    module.routes.filter((route) => (route as { index?: boolean }).index !== true),
  );

  return [
    {
      element: <RootProviders />,
      children: [
        { index: true, element: <HomeRedirect /> },
        {
          element: <AppLayout />,
          children: [...privateRoutes, { path: '*', element: <NotFoundPage /> }],
        },
        ...publicRoutes,
      ],
    },
  ];
}

export default function App(): ReactElement {
  const router = useMemo(() => createBrowserRouter(buildRouteTree()), []);

  return (
    <ErrorBoundary
      title="应用启动失败"
      hint="请查看浏览器控制台。若为模块清单问题，修好后保存即可自动刷新。"
    >
      <ManifestGuard>
        <RouterProvider router={router} />
      </ManifestGuard>
    </ErrorBoundary>
  );
}