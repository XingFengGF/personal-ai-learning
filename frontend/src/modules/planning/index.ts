import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 「目标与计划」模块（id 必须等于目录名 ``planning``）。
 *
 * - 挂载点 ``/planning``；子路由均为相对路径（``goals`` / ``plans`` / ``tasks``）；
 * - ``requiresSpace: true``：没有选择空间时由 ModuleOutlet 统一渲染「请选择空间」；
 * - 数据全部来自后端 ``/api/v1/planning``（goals / plans / tasks / capacity / exams）。
 */
const planningModule: FrontendModule = {
  id: 'planning',
  title: '目标与计划',
  description: '目标 → 计划 → 任务的闭环：今日任务、容量配额与考试倒计时。',
  nav: { label: '目标与计划', icon: 'chart', order: 30 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default planningModule;