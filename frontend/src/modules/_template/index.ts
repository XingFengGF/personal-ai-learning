import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 模板模块（目录以 ``_`` 开头 ⇒ registry 不发现，也不会被打进 bundle）。
 *
 * 生成真实模块：
 *   pnpm new:module wrongbook --title "错题本"
 *
 * 生成后要做的只有三件事：改 api.ts 的请求、改页面、按需改 nav.order。
 */
const __module_name__Module: FrontendModule = {
  id: '__module_name__',
  title: '__MODULE_TITLE__',
  description: '由 _template 生成的模块：把 api.ts 换成真实接口，页面按需要改写。',
  nav: { label: '__MODULE_TITLE__', icon: 'grid', order: 900 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default __module_name__Module;