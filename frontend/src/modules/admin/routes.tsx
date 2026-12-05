import type { RouteObject } from 'react-router-dom';

import AdminOverviewPage from './AdminOverviewPage';
import AdminReviewPage from './AdminReviewPage';
import AdminSpacesPage from './AdminSpacesPage';

/**
 * 模块路由（挂在 ``/admin`` 下）：
 *   - ``/admin``          概览：角色、待审核/待确认数量、快捷入口；
 *   - ``/admin/review``   贡献审核（通过可编辑字段 / 拒绝填原因）；
 *   - ``/admin/spaces``   空间列表 + 新建 + 成员 + 邀请 + 切换空间。
 *
 * 权限闸门（``AdminGate``）在每个页面内部，而不是路由层：这样非管理员也能看到
 * 「需要管理员」的说明页，而不是 404/白屏。
 */
export const routes: RouteObject[] = [
  { index: true, element: <AdminOverviewPage /> },
  { path: 'review', element: <AdminReviewPage /> },
  { path: 'spaces', element: <AdminSpacesPage /> },
];