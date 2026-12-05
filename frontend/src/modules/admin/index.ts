import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 平台管理员控制台。
 *
 * - 三条路由：``/admin``（概览）、``/admin/review``（贡献审核）、
 *   ``/admin/spaces``（空间与成员）；路由与导航由 registry 自动发现；
 * - 角色来自 `GET /identity/auth/me` 的 `user.platform_role`（kernel AuthProvider
 *   缓存），非 admin 在页面内看到「需要管理员」而不是白屏；
 * - 后端所有管理接口都会再次校验管理员/成员资格，前端闸门只负责体验。
 */
const adminModule: FrontendModule = {
  id: 'admin',
  title: '管理',
  description:
    '平台管理员控制台：贡献审核（通过可编辑字段 / 拒绝填原因）、空间与成员管理、待确认事项。',
  nav: { label: '管理', icon: 'chart', order: 90 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default adminModule;