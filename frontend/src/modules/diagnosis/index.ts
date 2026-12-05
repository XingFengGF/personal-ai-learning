import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 诊断模块：路由 ``/diagnosis``（入口）与 ``/diagnosis/:sessionId``（会话）。
 *
 * 后端 ``/api/v1/diagnosis`` 共 7 条路由（见 ``api.ts``），依赖登录 + space：
 * 会话、证据与结论都按 space 隔离，所以 ``requiresSpace: true``。
 */
const diagnosisModule: FrontendModule = {
  id: 'diagnosis',
  title: '诊断',
  description: '用一组题快速摸清知识点掌握情况：逐题自评，最多 20 题，结论按知识点给三档。',
  nav: { label: '诊断', icon: 'spark', order: 33 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default diagnosisModule;