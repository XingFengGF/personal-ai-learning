import type { RouteObject } from 'react-router-dom';

import GraphPage from './GraphPage';

/**
 * 模块路由（挂在 ``/graph`` 下，由 registry 自动发现）。
 *
 * 只要一个页面：筛选、搜索、树浏览、详情抽屉都在 ``/graph`` 同一屏内，
 * 抽屉的选中节点是页面状态，不改 URL（深链入口见 ``?node=`` / ``?edge=``）。
 */
export const routes: RouteObject[] = [{ index: true, element: <GraphPage /> }];