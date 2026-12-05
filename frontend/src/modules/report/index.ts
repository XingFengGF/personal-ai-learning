import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 学习报告模块：路由 ``/report``（见 routes.tsx），导航排序 45。
 *
 * 数据来自 ``/platform/growth``（overview / report / snapshots），
 * 需要登录且必须有 space 上下文（report 里的证据、掌握度都是 space 级数据）。
 */
const reportModule: FrontendModule = {
  id: 'report',
  title: '学习报告',
  description: '按日 / 周 / 月汇总证据、掌握度、任务、薄弱点、最大提升与下一步建议。',
  nav: { label: '学习报告', icon: 'chart', order: 45 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default reportModule;