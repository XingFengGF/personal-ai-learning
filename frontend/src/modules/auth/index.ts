import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * auth 模块：登录 / 注册 / 登出。
 *
 * ``requiresAuth: false`` 让它成为**公共模块**——路由挂根路径（``/login`` 等）、
 * 不套 Layout、不做登录守卫。这是 registry 里唯一的特殊规则，其余模块一律
 * 挂在 ``/<id>/*`` 下。
 */
const authModule: FrontendModule = {
  id: 'auth',
  title: '账号与空间',
  description: '登录、注册与登出；公共路由，不需要登录态，也不套用应用外壳。',
  requiresAuth: false,
  requiresSpace: false,
  routes,
};

export default authModule;