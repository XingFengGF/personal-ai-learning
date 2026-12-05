/** 知识点 id → 名称 的只读映射（多个页面共用一次查询）。 */
import { useMemo } from 'react';

import { listKnowledgeNodes } from '../api/knowledge';
import type { ApiError } from '../api/client';
import { useAsyncData } from './useAsyncData';

export interface KnowledgeNames {
  /** key 是 knowledge_point_id。 */
  names: ReadonlyMap<string, string>;
  loading: boolean;
  error: ApiError | null;
}

export function useKnowledgeNames(enabled = true): KnowledgeNames {
  const { data, loading, error } = useAsyncData(
    () => listKnowledgeNodes({ limit: 200 }),
    [],
    { enabled },
  );

  const names = useMemo(() => {
    const map = new Map<string, string>();
    for (const node of data?.items ?? []) map.set(node.id, node.name);
    return map;
  }, [data]);

  return { names, loading, error };
}

/** 名称查不到时退化显示短 id，避免界面出现空白。 */
export function knowledgeLabel(names: ReadonlyMap<string, string>, id: string): string {
  return names.get(id) ?? `知识点 ${id.slice(0, 8)}…`;
}