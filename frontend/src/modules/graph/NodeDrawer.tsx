import { useEffect, useMemo } from 'react';
import type { ReactElement } from 'react';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { getKnowledgeNode, listChildren, listPrerequisites } from './api';
import type { KnowledgeNode } from '../../kernel/api/types';
import { EdgeWeightEditor } from './EdgeWeightEditor';
import type { EdgePermission } from './useEdgePermission';

interface NodeDrawerProps {
  nodeId: string;
  /** ``/graph?edge=<uuid>`` 的预填值。 */
  edgeInitial: string;
  permission: EdgePermission;
  onClose: () => void;
  /** 在抽屉里点「子节点 / 先修节点」时切到另一个节点（抽屉不关）。 */
  onNavigate: (nodeId: string) => void;
}

/**
 * 节点详情抽屉。
 *
 * 数据来源（三个请求并行，各自三件套）：
 * - ``GET /knowledge/nodes/{id}`` —— 名称 / 编码 / 描述等基本信息；
 * - ``GET /knowledge/nodes/{id}/children`` —— 直接子节点（点击可继续下钻）；
 * - ``GET /knowledge/nodes/{id}/prerequisites?max_depth=3`` —— 先修链（由近到远）。
 */
export function NodeDrawer({
  nodeId,
  edgeInitial,
  permission,
  onClose,
  onNavigate,
}: NodeDrawerProps): ReactElement {
  const { currentSpaceId } = useAuth();

  const node = useAsyncData(() => getKnowledgeNode(nodeId), [nodeId, currentSpaceId]);
  const children = useAsyncData(() => listChildren(nodeId, 100), [nodeId, currentSpaceId]);
  const prerequisites = useAsyncData(
    () => listPrerequisites(nodeId, 3),
    [nodeId, currentSpaceId],
  );

  // Esc 关闭（遮罩点击也关闭，见下面的 overlay）。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  /**
   * 后端 ``prerequisite_ids`` 是按「离目标节点由近到远」排的，
   * ``nodes`` 只保证集合一致；这里按 id 顺序重排，保证展示顺序稳定。
   */
  const prerequisiteRows = useMemo<KnowledgeNode[]>(() => {
    const data = prerequisites.data;
    if (!data) return [];
    const byId = new Map(data.nodes.map((item) => [item.id, item] as const));
    const ordered: KnowledgeNode[] = [];
    for (const id of data.prerequisite_ids) {
      const hit = byId.get(id);
      if (hit) ordered.push(hit);
    }
    // 极端情况（后端返回的 nodes 比 ids 多）也不丢数据。
    for (const item of data.nodes) {
      if (!ordered.some((entry) => entry.id === item.id)) ordered.push(item);
    }
    return ordered;
  }, [prerequisites.data]);

  const detail = node.data;
  const childItems = children.data?.items ?? [];

  return (
    <div className="graph-drawer-overlay" role="presentation" onClick={onClose}>
      <aside
        className="graph-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="graph-drawer-title"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="graph-drawer__head">
          <div className="graph-drawer__titleblock">
            <h2 className="graph-drawer__title" id="graph-drawer-title">
              {detail?.name ?? '节点详情'}
            </h2>
            <div className="row graph-drawer__badges">
              {detail ? (
                <>
                  <span className="badge badge--violet">{detail.stage_tag}</span>
                  <span className="badge badge--sky">{detail.subject}</span>
                  <code className="mono graph-drawer__code">{detail.code}</code>
                </>
              ) : (
                <span className="muted mono">{nodeId}</span>
              )}
            </div>
          </div>
          <button type="button" className="icon-btn" aria-label="关闭详情" onClick={onClose}>
            ×
          </button>
        </header>

        <div className="graph-drawer__body">
          {node.loading ? <LoadingBlock label="加载节点详情…" /> : null}

          {!node.loading && node.error ? (
            <ErrorState
              error={node.error}
              title="节点详情加载失败"
              onRetry={node.reload}
              hint="GET /knowledge/nodes/{id} 需要 space 上下文；节点被当前 space 的 remove 覆写隐藏时返回 404。"
            />
          ) : null}

          {detail ? (
            <>
              <section className="graph-section">
                <h3 className="graph-section__title">基本信息</h3>
                <dl className="graph-facts">
                  <div>
                    <dt>名称</dt>
                    <dd>{detail.name}</dd>
                  </div>
                  <div>
                    <dt>编码</dt>
                    <dd className="mono">{detail.code}</dd>
                  </div>
                  <div>
                    <dt>学段 / 学科</dt>
                    <dd>
                      {detail.stage_tag} · {detail.subject}
                    </dd>
                  </div>
                  <div>
                    <dt>排序 ordinal</dt>
                    <dd>{detail.ordinal}</dd>
                  </div>
                  <div>
                    <dt>图谱版本</dt>
                    <dd className="mono">{detail.graph_version ?? '—'}</dd>
                  </div>
                  <div>
                    <dt>父节点</dt>
                    <dd>
                      {detail.parent_id ? (
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          onClick={() => detail.parent_id && onNavigate(detail.parent_id)}
                        >
                          查看父节点
                        </button>
                      ) : (
                        '根节点'
                      )}
                    </dd>
                  </div>
                </dl>
                <p className="graph-description">
                  {detail.description?.trim() ? detail.description : '（该节点没有填写描述）'}
                </p>
                <p className="muted mono graph-nodeid">节点 ID：{detail.id}</p>
              </section>

              <section className="graph-section">
                <div className="graph-section__head">
                  <h3 className="graph-section__title">
                    子节点
                    {children.data ? (
                      <span className="muted"> · {children.data.total}</span>
                    ) : null}
                  </h3>
                  {children.error ? (
                    <button type="button" className="btn btn--ghost btn--sm" onClick={children.reload}>
                      重试
                    </button>
                  ) : null}
                </div>

                {children.loading ? <LoadingBlock label="加载子节点…" /> : null}
                {!children.loading && children.error ? (
                  <ErrorState error={children.error} title="子节点加载失败" onRetry={children.reload} />
                ) : null}
                {!children.loading && !children.error && childItems.length === 0 ? (
                  <EmptyState
                    compact
                    glyph="🍃"
                    title="没有子节点"
                    description="该节点是叶子节点，或者子节点被当前 space 的覆写隐藏了。"
                  />
                ) : null}
                {childItems.length > 0 ? (
                  <ul className="graph-related">
                    {childItems.map((child) => (
                      <li key={child.id}>
                        <button
                          type="button"
                          className="graph-related__item"
                          onClick={() => onNavigate(child.id)}
                        >
                          <span className="graph-related__name">{child.name}</span>
                          <code className="mono muted">{child.code}</code>
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </section>

              <section className="graph-section">
                <div className="graph-section__head">
                  <h3 className="graph-section__title">
                    先修链
                    {prerequisites.data ? (
                      <span className="muted"> · {prerequisites.data.prerequisite_ids.length}</span>
                    ) : null}
                  </h3>
                  {prerequisites.error ? (
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      onClick={prerequisites.reload}
                    >
                      重试
                    </button>
                  ) : null}
                </div>
                <p className="graph-section__hint">
                  <code>GET /knowledge/nodes/&#123;id&#125;/prerequisites?max_depth=3</code>
                  ，只跟 <code>prerequisite</code> 边，按离当前节点由近到远排列。
                </p>

                {prerequisites.loading ? <LoadingBlock label="加载先修链…" /> : null}
                {!prerequisites.loading && prerequisites.error ? (
                  <ErrorState
                    error={prerequisites.error}
                    title="先修链加载失败"
                    onRetry={prerequisites.reload}
                  />
                ) : null}
                {!prerequisites.loading && !prerequisites.error && prerequisiteRows.length === 0 ? (
                  <EmptyState
                    compact
                    glyph="🌱"
                    title="没有先修节点"
                    description="该节点没有入边的 prerequisite 关系，可以作为起点。"
                  />
                ) : null}
                {prerequisiteRows.length > 0 ? (
                  <ol className="graph-prereq">
                    {prerequisiteRows.map((item, index) => (
                      <li key={item.id}>
                        <span className="graph-prereq__rank">P{index + 1}</span>
                        <button
                          type="button"
                          className="graph-related__item"
                          onClick={() => onNavigate(item.id)}
                        >
                          <span className="graph-related__name">{item.name}</span>
                          <code className="mono muted">{item.code}</code>
                        </button>
                      </li>
                    ))}
                  </ol>
                ) : null}
              </section>

              {permission.canEdit ? (
                <section className="graph-section graph-section--edit">
                  <div className="graph-section__head">
                    <h3 className="graph-section__title">边权重（0–100）</h3>
                    <span className="badge badge--violet">
                      {permission.platformRole ?? '—'} / {permission.spaceRole ?? '—'}
                    </span>
                  </div>
                  <p className="graph-section__hint">
                    仅 <code>admin</code> / <code>teacher</code> / <code>owner</code> 可写；
                    后端按当前 space 角色校验，角色不够会返回 <code>403 write_requires_role</code>。
                  </p>
                  {!permission.spaceAllows ? (
                    <div className="notice notice--warn">
                      当前 space 角色是 <code>{permission.spaceRole ?? '未知'}</code>，
                      只有平台角色够格。保存时后端仍会按 space 角色校验，可能返回 403。
                    </div>
                  ) : null}
                  <EdgeWeightEditor initialEdgeId={edgeInitial} />
                </section>
              ) : null}
            </>
          ) : null}
        </div>
      </aside>
    </div>
  );
}