import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 知识图谱模块（只读浏览 + 边权重维护）。
 *
 * - ``/graph``：学段 / 学科筛选 + 树形浏览（≤3 层，展开 / 收起）+ 节点详情抽屉；
 * - 搜索：``GET /knowledge/graph/search``，点击结果在树里定位并打开详情；
 * - 边权重编辑仅对 ``admin`` / ``teacher`` / ``owner`` 显示（角色来自
 *   ``GET /identity/auth/me``，判定失败时隐藏入口）。
 *
 * 后端接口全部在 ``/api/v1/knowledge`` 下，**没有**「列出边」的接口，
 * 因此边权重编辑需要粘贴 ``knowledge_edges.id``（见 EdgeWeightEditor）。
 */
const graphModule: FrontendModule = {
  id: 'graph',
  title: '知识图谱',
  description: '知识点层级树、搜索定位、节点详情与先修链，边权重（0–100）维护。',
  nav: { label: '知识图谱', icon: 'spark', order: 42 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default graphModule;