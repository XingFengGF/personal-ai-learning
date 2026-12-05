/**
 * graph 模块的数据层：知识图谱树 / 搜索 / 节点详情 / 先修链 / 子节点 / 边权重。
 *
 * 后端挂载点：``/api/v1/knowledge``（``app/kernel/registry.mount`` 用模块名拼前缀），
 * 字段名逐字对齐 ``backend/app/modules/knowledge/schemas.py``：
 *
 * | 前端函数 | 后端路由 |
 * | --- | --- |
 * | ``getGraphTree`` | ``GET /knowledge/graph/tree`` |
 * | ``searchGraphNodes`` | ``GET /knowledge/graph/search`` |
 * | ``getKnowledgeNode`` | ``GET /knowledge/nodes/{id}`` |
 * | ``listPrerequisites`` | ``GET /knowledge/nodes/{id}/prerequisites`` |
 * | ``listChildren`` | ``GET /knowledge/nodes/{id}/children`` |
 * | ``updateEdgeWeight`` | ``POST /knowledge/graph/edges/{id}/weight`` |
 *
 * 注意：后端**没有**「列出边」的接口（``/edges`` 只有 POST / DELETE），
 * 因此边权重编辑需要用户提供 ``knowledge_edges.id``；页面里给了输入框与说明。
 */
import { api } from '../../kernel/api/client';
import type { KnowledgeNode, KnowledgeNodeList } from '../../kernel/api/types';

/** 模块内统一的 API 前缀。 */
export const KNOWLEDGE_PATH = '/knowledge';

/**
 * 树的最大层级：后端 ``graph_tree`` 把 ``max_depth`` 夹在 1..3
 * （``Query(ge=1, le=DEFAULT_TREE_DEPTH)``，默认也是 3），传更大值会 422。
 */
export const TREE_MAX_DEPTH = 3;

/** 先修链默认深度（后端 ``DEFAULT_MAX_DEPTH``，上限更大，这里跟页面语义一致取 3）。 */
export const PREREQ_MAX_DEPTH = 3;

/** ``GraphTreeNode``：后端返回的嵌套树节点（``children`` 到 ``max_depth`` 截断）。 */
export interface GraphTreeNode {
  id: string;
  stage_tag: string;
  subject: string;
  code: string;
  name: string;
  description: string | null;
  parent_id: string | null;
  ordinal: number;
  metadata: Record<string, unknown>;
  /** 1 表示根，2/3 表示层深；超过 ``max_depth`` 的节点不会出现在 ``children`` 里。 */
  depth: number;
  children: GraphTreeNode[];
}

/** ``GraphTreeResponse`` */
export interface GraphTreeResponse {
  stage_tag: string | null;
  subject: string | null;
  max_depth: number;
  total: number;
  returned: number;
  dropped: number;
  truncated: boolean;
  roots: GraphTreeNode[];
}

/** ``GraphSearchItem`` */
export interface GraphSearchItem {
  id: string;
  stage_tag: string;
  subject: string;
  code: string;
  name: string;
  description: string | null;
  parent_id: string | null;
  ordinal: number;
  metadata: Record<string, unknown>;
  /** 命中的字段名（``name`` / ``code`` / ``description``）。 */
  matched_fields: string[];
}

/** ``GraphSearchResponse`` */
export interface GraphSearchResponse {
  q: string;
  items: GraphSearchItem[];
  total: number;
  limit: number;
  offset: number;
}

/** ``PrerequisiteResponse``：``nodes`` 已按「离目标节点由近到远」排序。 */
export interface PrerequisiteResponse {
  node_id: string;
  max_depth: number;
  prerequisite_ids: string[];
  nodes: KnowledgeNode[];
}

/** ``KnowledgeEdgeOut`` */
export interface KnowledgeEdge {
  id: string;
  from_node_id: string;
  to_node_id: string;
  relation_type: string;
  weight: number;
  source_ref: string | null;
  graph_version: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface TreeQuery {
  stageTag?: string;
  subject?: string;
  maxDepth?: number;
}

/** ``GET /knowledge/graph/tree`` —— 学段 / 学科过滤，最多 3 层。 */
export function getGraphTree(query: TreeQuery = {}): Promise<GraphTreeResponse> {
  return api.get<GraphTreeResponse>(`${KNOWLEDGE_PATH}/graph/tree`, {
    query: {
      stage_tag: emptyToUndefined(query.stageTag),
      subject: emptyToUndefined(query.subject),
      max_depth: clampDepth(query.maxDepth ?? TREE_MAX_DEPTH),
    },
  });
}

export interface SearchQuery {
  stageTag?: string;
  subject?: string;
  limit?: number;
}

/** ``GET /knowledge/graph/search`` —— ``q`` 长度 1..100（后端 422 校验）。 */
export function searchGraphNodes(q: string, query: SearchQuery = {}): Promise<GraphSearchResponse> {
  return api.get<GraphSearchResponse>(`${KNOWLEDGE_PATH}/graph/search`, {
    query: {
      q: q.trim().slice(0, 100),
      stage_tag: emptyToUndefined(query.stageTag),
      subject: emptyToUndefined(query.subject),
      limit: query.limit ?? 30,
    },
  });
}

/** ``GET /knowledge/nodes/{id}`` */
export function getKnowledgeNode(nodeId: string): Promise<KnowledgeNode> {
  return api.get<KnowledgeNode>(`${KNOWLEDGE_PATH}/nodes/${encodeURIComponent(nodeId)}`);
}

/** ``GET /knowledge/nodes/{id}/prerequisites?max_depth=3`` */
export function listPrerequisites(
  nodeId: string,
  maxDepth: number = PREREQ_MAX_DEPTH,
): Promise<PrerequisiteResponse> {
  return api.get<PrerequisiteResponse>(
    `${KNOWLEDGE_PATH}/nodes/${encodeURIComponent(nodeId)}/prerequisites`,
    { query: { max_depth: Math.max(0, Math.min(10, Math.trunc(maxDepth))) } },
  );
}

/** ``GET /knowledge/nodes/{id}/children`` */
export function listChildren(nodeId: string, limit = 100): Promise<KnowledgeNodeList> {
  return api.get<KnowledgeNodeList>(
    `${KNOWLEDGE_PATH}/nodes/${encodeURIComponent(nodeId)}/children`,
    { query: { limit, offset: 0 } },
  );
}

/**
 * ``POST /knowledge/graph/edges/{id}/weight``
 *
 * 仅 ``admin`` / ``teacher`` / ``owner`` 可写（后端 ``require_editor`` 校验
 * ``ctx.role``），其余角色返回 403 ``write_requires_role``。
 */
export function updateEdgeWeight(edgeId: string, weight: number): Promise<KnowledgeEdge> {
  return api.post<KnowledgeEdge>(
    `${KNOWLEDGE_PATH}/graph/edges/${encodeURIComponent(edgeId)}/weight`,
    { weight },
  );
}

/**
 * ``GET /knowledge/nodes`` —— 只用来给筛选下拉收集「出现过的学段 / 学科」。
 *
 * 筛选候选不是业务关键路径：请求失败时页面继续可用（下拉退化为「全部」）。
 */
export function listNodeSamples(limit = 200): Promise<KnowledgeNodeList> {
  return api.get<KnowledgeNodeList>(`${KNOWLEDGE_PATH}/nodes`, {
    query: { limit, offset: 0 },
  });
}

// ------------------------------------------------------------------ 小工具

function emptyToUndefined(value: string | undefined): string | undefined {
  const trimmed = (value ?? '').trim();
  return trimmed ? trimmed : undefined;
}

function clampDepth(value: number): number {
  return Math.max(1, Math.min(TREE_MAX_DEPTH, Math.trunc(value)));
}