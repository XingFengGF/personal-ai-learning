import type { RouteObject } from 'react-router-dom';

import ProjectDetailPage from './ProjectDetailPage';
import ProjectsPage from './ProjectsPage';

/**
 * 模块内路由（**相对路径**，自动挂在 ``/projects`` 下）。
 *
 *   /projects            项目列表 + 新建表单（状态 / 类型筛选）
 *   /projects/:projectId 详情 + 里程碑（新建 / 编辑 / 完成）+ 概览 + 状态机
 */
export const routes: RouteObject[] = [
  { index: true, element: <ProjectsPage /> },
  { path: ':projectId', element: <ProjectDetailPage /> },
];