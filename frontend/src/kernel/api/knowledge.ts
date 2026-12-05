/** 知识点只读接口（dashboard / practice 共用，避免模块之间互相 import）。 */
import { api } from './client';
import type { KnowledgeNodeList } from './types';

export interface ListKnowledgeNodesParams {
  stage_tag?: string;
  subject?: string;
  limit?: number;
  offset?: number;
}

export function listKnowledgeNodes(
  params: ListKnowledgeNodesParams = {},
): Promise<KnowledgeNodeList> {
  return api.get<KnowledgeNodeList>('/knowledge/nodes', {
    query: {
      limit: params.limit ?? 200,
      offset: params.offset ?? 0,
      stage_tag: params.stage_tag,
      subject: params.subject,
    },
  });
}