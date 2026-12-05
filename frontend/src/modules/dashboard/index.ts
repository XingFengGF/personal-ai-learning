import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

const dashboardModule: FrontendModule = {
  id: 'dashboard',
  title: '今日任务',
  description: '今日任务、容量配额与知识点掌握状态（数据来自 planning / attempts）。',
  nav: { label: '今日任务', icon: 'dashboard', order: 10 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default dashboardModule;