import type { RouteObject } from 'react-router-dom';

import GoalsPage from './GoalsPage';
import PlanningPage from './PlanningPage';
import PlansPage from './PlansPage';
import TasksPage from './TasksPage';

/**
 * 模块内路由（**相对路径**，自动挂在 ``/planning`` 下）。
 *
 *   /planning         概览：今日任务 / 容量 / 考试倒计时
 *   /planning/goals   目标列表 + 新建 + 归档 + 展开关联计划
 *   /planning/plans   计划列表 + 新建 + 关联目标
 *   /planning/tasks   任务筛选 / 新建 / 编辑 / 完成
 */
export const routes: RouteObject[] = [
  { index: true, element: <PlanningPage /> },
  { path: 'goals', element: <GoalsPage /> },
  { path: 'plans', element: <PlansPage /> },
  { path: 'tasks', element: <TasksPage /> },
];