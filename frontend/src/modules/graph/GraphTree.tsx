import type { ReactElement } from 'react';

import type { GraphTreeNode } from './api';

interface GraphTreeProps {
  roots: readonly GraphTreeNode[];
  expanded: ReadonlySet<string>;
  selectedId: string | null;
  highlightId: string | null;
  onToggle: (nodeId: string) => void;
  onSelect: (node: GraphTreeNode) => void;
}

/**
 * 树形浏览（最多 3 层，来自 ``GET /knowledge/graph/tree`` 的嵌套 ``roots``）。
 *
 * 展开状态是**客户端**的：树已经在一次请求里取回 ≤3 层，展开/收起只控制渲染。
 * 更深的节点后端按 ``max_depth`` 截断并计入 ``dropped``，页面顶部会提示。
 */
export function GraphTree({
  roots,
  expanded,
  selectedId,
  highlightId,
  onToggle,
  onSelect,
}: GraphTreeProps): ReactElement {
  return (
    <ul className="graph-tree" role="tree" aria-label="知识图谱树">
      {roots.map((node) => (
        <TreeNodeRow
          key={node.id}
          node={node}
          depth={1}
          expanded={expanded}
          selectedId={selectedId}
          highlightId={highlightId}
          onToggle={onToggle}
          onSelect={onSelect}
        />
      ))}
    </ul>
  );
}

interface TreeNodeRowProps {
  node: GraphTreeNode;
  depth: number;
  expanded: ReadonlySet<string>;
  selectedId: string | null;
  highlightId: string | null;
  onToggle: (nodeId: string) => void;
  onSelect: (node: GraphTreeNode) => void;
}

function TreeNodeRow({
  node,
  depth,
  expanded,
  selectedId,
  highlightId,
  onToggle,
  onSelect,
}: TreeNodeRowProps): ReactElement {
  const hasChildren = node.children.length > 0;
  const isOpen = expanded.has(node.id);
  const isSelected = selectedId === node.id;
  const isHighlighted = highlightId === node.id;

  return (
    <li className="graph-tree__node" role="treeitem" aria-expanded={hasChildren ? isOpen : undefined}>
      <div
        id={`graph-node-${node.id}`}
        className={[
          'graph-tree__row',
          isSelected ? 'graph-tree__row--selected' : '',
          isHighlighted ? 'graph-tree__row--flash' : '',
        ]
          .filter(Boolean)
          .join(' ')}
        style={{ paddingLeft: `${8 + (depth - 1) * 18}px` }}
      >
        <button
          type="button"
          className="graph-tree__toggle"
          aria-label={hasChildren ? (isOpen ? `收起 ${node.name}` : `展开 ${node.name}`) : undefined}
          aria-hidden={hasChildren ? undefined : true}
          disabled={!hasChildren}
          tabIndex={hasChildren ? 0 : -1}
          onClick={() => onToggle(node.id)}
        >
          {hasChildren ? (isOpen ? '▾' : '▸') : '·'}
        </button>

        <button
          type="button"
          className="graph-tree__title"
          onClick={() => onSelect(node)}
          title={node.description ?? node.name}
        >
          <span className="graph-tree__name">{node.name}</span>
          <code className="graph-tree__code">{node.code}</code>
          {hasChildren ? (
            <span className="badge badge--sm badge--slate">{node.children.length}</span>
          ) : null}
        </button>

        {node.description ? (
          <span className="graph-tree__desc truncate">{node.description}</span>
        ) : null}
      </div>

      {hasChildren && isOpen ? (
        <ul className="graph-tree__children">
          {node.children.map((child) => (
            <TreeNodeRow
              key={child.id}
              node={child}
              depth={depth + 1}
              expanded={expanded}
              selectedId={selectedId}
              highlightId={highlightId}
              onToggle={onToggle}
              onSelect={onSelect}
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}