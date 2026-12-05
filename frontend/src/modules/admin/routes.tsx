import type { RouteObject } from 'react-router-dom';

import AdminOverviewPage from './AdminOverviewPage';
import AdminReviewPage from './AdminReviewPage';
import AdminSpacesPage from './AdminSpacesPage';
import AdminUsersPage from './AdminUsersPage';

/**
 * 模块路由（挂在 ``/admin`` 下）：
 *   - ``/admin``          概览：角色、待审核/待确认数量、快捷入口；
 *   - ``/admin/review``   贡献审核（通过可编辑字段 / 拒绝填原因）；
 *   - ``/admin/spaces``   空间列表 + 新建 + 成员 + 邀请 + 切换空间；
 *   - ``/admin/users``    用户激活（注册后 ``is_active=false`` 的账号）。
 *
 * 权限闸门（``AdminGate``）在每个页面内部，而不是路由层：这样非管理员也能看到
 * 「需要管理员」的说明页，而不是 404/白屏。space 闸门同理由页面自己决定
 * （见 ``AdminSpaceGate``）：``/admin/spaces`` 在没有任何空间时也必须能进，
 * 否则「空库 → 管理员建第一个空间」的通路就被堵死。
 */
export const routes: RouteObject[] = [
  { index: true, element: <AdminOverviewPage /> },
  { path: 'review', element: <AdminReviewPage /> },
  { path: 'spaces', element: <AdminSpacesPage /> },
  { path: 'users', element: <AdminUsersPage /> },
];