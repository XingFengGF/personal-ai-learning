import { useCallback, useEffect, useMemo, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { useSearchParams } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import {
  getGraphTree,
  listNodeSamples,
  searchGraphNodes,
  TREE_MAX_DEPTH,
} from './api';
import { GraphTree } from './GraphTree';
import { NodeDrawer } from './NodeDrawer';
import { collectExpandableIds, countTreeNodes, findAncestorIds } from './treeUtils';
import { useEdgePermission } from './useEdgePermission';
import './graph.css';

const SEARCH_LIMIT = 30;
const SEARCH_MAX_LENGTH = 100;

/**
 * ``/graph``：知识图谱浏览。
 *
 * - 学段 / 学科筛选 → ``GET /knowledge/graph/tree?stage_tag=&subject=&max_depth=3``；
 * - 树形浏览最多 3 层，展开 / 收起是纯客户端状态（树一次取回）；
 * - 搜索 → ``GET /knowledge/graph/search?q=&stage_tag=&subject=``，点击结果定位节点；
 * - 节点详情抽屉 → ``GET /knowledge/nodes/{id}`` + ``/children`` + ``/prerequisites``；
 * - 边权重编辑（仅 admin / teacher / owner）→ ``POST /knowledge/graph/edges/{id}/weight``。
 *
 * 深链参数（只读一次，不回写 URL）：``?stage=`` / ``?subject=`` / ``?q=`` /
 * ``?node=<uuid>``（直接打开详情抽屉）/ ``?edge=<uuid>``（预填边权重编辑器）。
 */
export default function GraphPage(): ReactElement {
  const { currentSpaceId, spaces } = useAuth();
  const toast = useToast();
  const [searchParams] = useSearchParams();
  const permission = useEdgePermission();

  const initialStage = searchParams.get('stage') ?? '';
  const initialSubject = searchParams.get('subject') ?? '';
  const initialQuery = (searchParams.get('q') ?? '').trim().slice(0, SEARCH_MAX_LENGTH);
  const initialNode = searchParams.get('node') ?? '';
  const edgeInitial = searchParams.get('edge') ?? '';

  const [stageTag, setStageTag] = useState(initialStage);
  const [subject, setSubject] = useState(initialSubject);
  const [searchInput, setSearchInput] = useState(initialQuery);
  const [searchTerm, setSearchTerm] = useState(initialQuery);
  const [selectedId, setSelectedId] = useState<string | null>(
    isUuid(initialNode) ? initialNode : null,
  );
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [highlightId, setHighlightId] = useState<string | null>(null);

  const tree = useAsyncData(
    () => getGraphTree({ stageTag, subject, maxDepth: TREE_MAX_DEPTH }),
    [stageTag, subject, currentSpaceId],
  );

  // 筛选候选：从一次节点抽样里取出现过的学段 / 学科（失败不影响主流程）。
  const samples = useAsyncData(() => listNodeSamples(200), [currentSpaceId]);

  const search = useAsyncData(
    () =>
      searchTerm
        ? searchGraphNodes(searchTerm, { stageTag, subject, limit: SEARCH_LIMIT })
        : Promise.resolve(null),
    [searchTerm, stageTag, subject, currentSpaceId],
    { enabled: searchTerm.length > 0 },
  );

  const currentSpaceStage =
    spaces.find((item) => item.space.space_id === currentSpaceId)?.space.stage_tag ?? null;

  const stageOptions = useMemo<string[]>(() => {
    const set = new Set<string>();
    if (currentSpaceStage) set.add(currentSpaceStage);
    for (const node of samples.data?.items ?? []) set.add(node.stage_tag);
    if (stageTag) set.add(stageTag);
    return [...set].sort((left, right) => left.localeCompare(right));
  }, [samples.data, currentSpaceStage, stageTag]);

  const subjectOptions = useMemo<string[]>(() => {
    const set = new Set<string>();
    for (const node of samples.data?.items ?? []) set.add(node.subject);
    if (subject) set.add(subject);
    return [...set].sort((left, right) => left.localeCompare(right));
  }, [samples.data, subject]);

  // 树加载完成后默认展开根节点（否则首屏只有几行根，看不出层级）。
  useEffect(() => {
    if (!tree.data) return;
    const rootIds = tree.data.roots.map((node) => node.id);
    setExpanded((previous) => {
      const next = new Set(previous);
      let changed = false;
      for (const id of rootIds) {
        if (!next.has(id)) {
          next.add(id);
          changed = true;
        }
      }
      return changed ? next : previous;
    });
  }, [tree.data]);

  // 高亮定位：先滚动到该行，2.6 秒后自动褪掉高亮。
  useEffect(() => {
    if (highlightId === null) return;
    const scrollTimer = window.setTimeout(() => {
      document
        .getElementById(`graph-node-${highlightId}`)
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }, 60);
    const clearTimer = window.setTimeout(() => setHighlightId(null), 2600);
    return () => {
      window.clearTimeout(scrollTimer);
      window.clearTimeout(clearTimer);
    };
  }, [highlightId]);

  const toggleNode = useCallback((nodeId: string): void => {
    setExpanded((previous) => {
      const next = new Set(previous);
      if (next.has(nodeId)) next.delete(nodeId);
      else next.add(nodeId);
      return next;
    });
  }, []);

  /** 点击搜索结果：展开祖先 → 高亮 → 打开详情抽屉。 */
  const locateNode = useCallback(
    (targetId: string, label: string): void => {
      // 树还没加载完时不做「定位失败」提示，直接打开详情即可。
      const ancestors = tree.data ? findAncestorIds(tree.data.roots, targetId) : null;
      if (ancestors !== null) {
        setExpanded((previous) => {
          const next = new Set(previous);
          for (const id of ancestors) next.add(id);
          return next;
        });
        setHighlightId(targetId);
      } else if (tree.data) {
        // 被 3 层上限截断 / 被筛选条件排除：仍然打开详情，但提示树里看不到。
        toast.info(`「${label}」不在当前树里（3 层上限或筛选条件），已在详情里打开。`);
      }
      setSelectedId(targetId);
    },
    [tree.data, toast],
  );

  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const trimmed = searchInput.trim().slice(0, SEARCH_MAX_LENGTH);
    setSearchTerm(trimmed);
  };

  const clearSearch = (): void => {
    setSearchInput('');
    setSearchTerm('');
  };

  const expandAll = (): void => {
    const roots = tree.data?.roots ?? [];
    setExpanded(new Set(collectExpandableIds(roots)));
  };

  const collapseAll = (): void => {
    setExpanded(new Set());
  };

  const roots = tree.data?.roots ?? [];
  const visibleCount = tree.data ? countTreeNodes(roots) : 0;
  const searchItems = search.data?.items ?? [];

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">知识图谱</h1>
          <p className="page__subtitle">
            按学段 / 学科浏览知识点层级，搜索后点击结果定位节点；点节点行打开详情（描述、子节点、先修链）。
          </p>
        </div>
        <button type="button" className="btn btn--ghost" onClick={tree.reload}>
          刷新
        </button>
      </header>

      <section className="card graph-filters">
        <div className="field">
          <label htmlFor="graph-stage">学段 stage_tag</label>
          <select
            id="graph-stage"
            className="select"
            value={stageTag}
            onChange={(event) => setStageTag(event.target.value)}
          >
            <option value="">全部学段</option>
            {stageOptions.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label htmlFor="graph-subject">学科 subject</label>
          <select
            id="graph-subject"
            className="select"
            value={subject}
            onChange={(event) => setSubject(event.target.value)}
          >
            <option value="">全部学科</option>
            {subjectOptions.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </div>

        <div className="graph-filters__meta">
          <span className="muted">
            {tree.data
              ? `共 ${tree.data.total} 个节点 · 树上 ${visibleCount} 个`
              : '筛选条件作用于树与搜索'}
          </span>
          {samples.error ? (
            <span className="muted" title={samples.error.message}>
              筛选候选加载失败（{samples.error.code}）
            </span>
          ) : null}
          {stageTag || subject ? (
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => {
                setStageTag('');
                setSubject('');
              }}
            >
              清除筛选
            </button>
          ) : null}
        </div>
      </section>

      <div className="graph-layout">
        <section className="card graph-treecard">
          <div className="card__header">
            <h2 className="card__title">图谱树</h2>
            <div className="row graph-treecard__tools">
              <span className="badge badge--outline">≤ {TREE_MAX_DEPTH} 层</span>
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={expandAll}
                disabled={roots.length === 0}
              >
                全部展开
              </button>
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={collapseAll}
                disabled={roots.length === 0}
              >
                全部收起
              </button>
            </div>
          </div>

          {tree.data && (tree.data.dropped > 0 || tree.data.truncated) ? (
            <div className="notice notice--warn graph-treecard__notice">
              {tree.data.dropped > 0 ? (
                <span>
                  深于第 {tree.data.max_depth} 层的 {tree.data.dropped} 个节点未返回（后端按 max_depth 截断）。
                </span>
              ) : null}
              {tree.data.truncated ? (
                <span>
                  结果被截断：共 {tree.data.total} 个节点，只返回了前 {tree.data.returned} 个。
                </span>
              ) : null}
            </div>
          ) : null}

          {tree.loading ? <LoadingBlock label="加载图谱树…" /> : null}

          {!tree.loading && tree.error ? (
            <ErrorState
              error={tree.error}
              title="图谱树加载失败"
              onRetry={tree.reload}
              hint="GET /knowledge/graph/tree 需要 space 上下文；请确认已登录并选择空间。"
            />
          ) : null}

          {!tree.loading && !tree.error && roots.length === 0 ? (
            <EmptyState
              glyph="🕸️"
              title="当前筛选下没有节点"
              description={
                stageTag || subject
                  ? '试试切换学段 / 学科，或清除筛选查看全量图谱。'
                  : '图谱里还没有知识点：可以通过 POST /knowledge/graph/import 或导入器写入数据。'
              }
              action={
                stageTag || subject ? (
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    onClick={() => {
                      setStageTag('');
                      setSubject('');
                    }}
                  >
                    清除筛选
                  </button>
                ) : undefined
              }
            />
          ) : null}

          {!tree.loading && !tree.error && roots.length > 0 ? (
            <GraphTree
              roots={roots}
              expanded={expanded}
              selectedId={selectedId}
              highlightId={highlightId}
              onToggle={toggleNode}
              onSelect={(node) => setSelectedId(node.id)}
            />
          ) : null}
        </section>

        <section className="card graph-searchcard">
          <div className="card__header">
            <h2 className="card__title">搜索</h2>
            <span className="muted">名称 / 编码 / 描述</span>
          </div>

          <form className="graph-search" onSubmit={handleSearchSubmit}>
            <input
              className="input"
              type="search"
              placeholder="例如 有理数 / math.middle.rational-numbers"
              aria-label="搜索知识点"
              maxLength={SEARCH_MAX_LENGTH}
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
            />
            <button type="submit" className="btn btn--primary">
              搜索
            </button>
            {searchTerm ? (
              <button type="button" className="btn btn--ghost" onClick={clearSearch}>
                清除
              </button>
            ) : null}
          </form>

          {searchTerm ? (
            <p className="graph-search__meta muted">
              “{searchTerm}” 命中 {search.data?.total ?? 0} 个节点
              {search.data && search.data.total > searchItems.length
                ? `，显示前 ${searchItems.length} 个`
                : ''}
            </p>
          ) : (
            <p className="graph-search__meta muted">
              输入关键词后回车 / 点搜索；点击结果会在左侧树里定位并打开详情。
            </p>
          )}

          {search.loading ? <LoadingBlock label="搜索中…" /> : null}

          {!search.loading && search.error ? (
            <ErrorState
              error={search.error}
              title="搜索失败"
              onRetry={search.reload}
              hint="GET /knowledge/graph/search 的 q 长度必须在 1–100 之间。"
            />
          ) : null}

          {!search.loading && !search.error && searchTerm && searchItems.length === 0 ? (
            <EmptyState
              compact
              glyph="🔍"
              title="没有匹配的知识点"
              description="换个关键词，或检查学段 / 学科筛选是否把结果排除了。"
            />
          ) : null}

          {searchItems.length > 0 ? (
            <ul className="graph-results">
              {searchItems.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`graph-result${
                      selectedId === item.id ? ' graph-result--active' : ''
                    }`}
                    onClick={() => locateNode(item.id, item.name)}
                  >
                    <span className="graph-result__head">
                      <span className="graph-result__name">{item.name}</span>
                      <code className="mono muted">{item.code}</code>
                    </span>
                    {item.description ? (
                      <span className="graph-result__desc truncate">{item.description}</span>
                    ) : null}
                    <span className="row graph-result__meta">
                      <span className="badge badge--sm badge--violet">{item.stage_tag}</span>
                      <span className="badge badge--sm badge--sky">{item.subject}</span>
                      {item.matched_fields.map((field) => (
                        <span key={field} className="badge badge--sm badge--outline">
                          {field}
                        </span>
                      ))}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : null}

          {permission.canEdit ? (
            <p className="graph-search__edit muted">
              你可以编辑边权重（当前角色 {permission.spaceRole ?? '—'} /{' '}
              {permission.platformRole ?? '—'}）：展开任一节点详情，在「边权重」里填写 edge ID 保存。
            </p>
          ) : null}
        </section>
      </div>

      <footer className="graph-footer muted">
        <span>接口：GET /knowledge/graph/tree · /graph/search · /nodes/&#123;id&#125; · /prerequisites · /children</span>
        <span>写：POST /knowledge/graph/edges/&#123;id&#125;/weight（admin / teacher / owner）</span>
      </footer>

      {selectedId ? (
        <NodeDrawer
          key={selectedId}
          nodeId={selectedId}
          edgeInitial={edgeInitial}
          permission={permission}
          onClose={() => setSelectedId(null)}
          onNavigate={(nextId) => setSelectedId(nextId)}
        />
      ) : null}
    </div>
  );
}