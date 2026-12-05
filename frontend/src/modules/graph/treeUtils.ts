/** 树结构的纯函数工具（不碰 DOM，便于推理与复用）。 */
import type { GraphTreeNode } from './api';

/** 广度优先索引：id → 节点（含所有层级的 children）。 */
export function indexTree(roots: readonly GraphTreeNode[]): Map<string, GraphTreeNode> {
  const index = new Map<string, GraphTreeNode>();
  const walk = (nodes: readonly GraphTreeNode[]): void => {
    for (const node of nodes) {
      index.set(node.id, node);
      walk(node.children);
    }
  };
  walk(roots);
  return index;
}

/**
 * 目标节点的祖先 id（由根到父，**不含**目标自己）。
 *
 * 目标不在树里（被 ``max_depth`` 截断 / 被筛选排除）时返回 ``null``，
 * 调用方据此提示「不在当前树范围内」。
 */
export function findAncestorIds(
  roots: readonly GraphTreeNode[],
  targetId: string,
): string[] | null {
  const walk = (nodes: readonly GraphTreeNode[], trail: string[]): string[] | null => {
    for (const node of nodes) {
      if (node.id === targetId) return trail;
      const found = walk(node.children, [...trail, node.id]);
      if (found !== null) return found;
    }
    return null;
  };
  return walk(roots, []);
}

/** 树里实际渲染出来的节点数（后端 ``returned`` 的客户端复核）。 */
export function countTreeNodes(roots: readonly GraphTreeNode[]): number {
  let total = 0;
  const walk = (nodes: readonly GraphTreeNode[]): void => {
    for (const node of nodes) {
      total += 1;
      walk(node.children);
    }
  };
  walk(roots);
  return total;
}

/** 所有「有子节点」的 id（用于「全部展开」）。 */
export function collectExpandableIds(roots: readonly GraphTreeNode[]): string[] {
  const ids: string[] = [];
  const walk = (nodes: readonly GraphTreeNode[]): void => {
    for (const node of nodes) {
      if (node.children.length > 0) ids.push(node.id);
      walk(node.children);
    }
  };
  walk(roots);
  return ids;
}

/** 树的最大实际深度（1 表示只有根）。 */
export function maxTreeDepth(roots: readonly GraphTreeNode[]): number {
  let deepest = 0;
  const walk = (nodes: readonly GraphTreeNode[], depth: number): void => {
    for (const node of nodes) {
      deepest = Math.max(deepest, depth);
      walk(node.children, depth + 1);
    }
  };
  walk(roots, 1);
  return deepest;
}