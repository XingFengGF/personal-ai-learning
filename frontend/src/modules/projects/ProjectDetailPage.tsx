import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import {
  completeMilestone,
  createMilestone,
  deleteProject,
  getProject,
  getProjectSummary,
  listMilestones,
  updateMilestone,
  updateProject,
} from './api';
import {
  clampRatio,
  dateInputToIso,
  describeError,
  evidenceCountsLabel,
  formatCounts,
  formatDate,
  formatDateTime,
  formatPercent,
  isoToDateInput,
  milestoneStatusMeta,
  projectStatusMeta,
  projectTypeMeta,
  readEvidence,
  stepRecordsLabel,
} from './format';
import type { Milestone, ProjectStatus } from './types';
import './projects.css';

/**
 * ``/projects/:id``：项目详情 + 里程碑 + 概览。
 *
 * 三个数据源各自独立三态，互不拖累：
 * - ``GET /projects/{id}``        → 项目信息与状态机入口
 * - ``GET /projects/{id}/milestones`` → 里程碑列表（新建 / 编辑 / 完成）
 * - ``GET /projects/{id}/summary``    → 进度 / E6 证据计数 / 下一个里程碑
 *
 * 权限：写接口要求「创建者或平台管理员」，非创建者渲染只读视图（后端 403 兜底）。
 */
export default function ProjectDetailPage(): ReactElement {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const toast = useToast();
  const { currentSpaceId, user } = useAuth();

  const id = projectId ?? '';
  const validId = isUuid(id);

  const project = useAsyncData(() => getProject(id), [id, currentSpaceId], {
    enabled: validId,
  });
  const milestones = useAsyncData(() => listMilestones(id), [id, currentSpaceId], {
    enabled: validId,
  });
  const summary = useAsyncData(() => getProjectSummary(id), [id, currentSpaceId], {
    enabled: validId,
  });

  const data = project.data;
  const milestoneList = milestones.data ?? [];
  const completedCount = milestoneList.filter((item) => item.status === 'completed').length;
  /** 创建者或平台管理员才能写（后端 ``require_owner``）。 */
  const canEdit =
    data !== null &&
    user !== null &&
    (data.user_id === user.user_id || user.platform_role === 'admin');

  // ---------------------------------------------------------------- 新建里程碑
  const [mTitle, setMTitle] = useState('');
  const [mDescription, setMDescription] = useState('');
  const [mDate, setMDate] = useState('');
  const [mSubmitting, setMSubmitting] = useState(false);

  // ---------------------------------------------------------------- 完成里程碑
  const [completingId, setCompletingId] = useState<string | null>(null);
  const [completeNote, setCompleteNote] = useState('');
  const [completeObjective, setCompleteObjective] = useState(true);
  const [completeSubmitting, setCompleteSubmitting] = useState(false);

  // ---------------------------------------------------------------- 编辑里程碑
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editSubmitting, setEditSubmitting] = useState(false);

  // ------------------------------------------------------------- 状态机与删除
  const [pendingStatus, setPendingStatus] = useState<ProjectStatus | null>(null);
  const [confirmArchive, setConfirmArchive] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  /** 任一写操作成功后统一刷新三个数据源（概览与列表会随里程碑变化）。 */
  const reloadAll = (): void => {
    project.reload();
    milestones.reload();
    summary.reload();
  };

  const handleCreateMilestone = async (
    event: FormEvent<HTMLFormElement>,
  ): Promise<void> => {
    event.preventDefault();
    const cleanTitle = mTitle.trim();
    if (!cleanTitle) {
      toast.error('里程碑标题不能为空');
      return;
    }
    setMSubmitting(true);
    try {
      const created = await createMilestone(id, {
        title: cleanTitle,
        description: mDescription.trim() ? mDescription.trim() : null,
        target_date: dateInputToIso(mDate),
      });
      toast.success(`里程碑「${created.title}」已添加`);
      setMTitle('');
      setMDescription('');
      setMDate('');
      reloadAll();
    } catch (error) {
      toast.error(describeError(error, '创建里程碑失败'));
    } finally {
      setMSubmitting(false);
    }
  };

  const openComplete = (milestone: Milestone): void => {
    setCompletingId(milestone.id);
    setCompleteNote('');
    setCompleteObjective(true);
    setEditingId(null);
  };

  const handleComplete = async (milestone: Milestone): Promise<void> => {
    const note = completeNote.trim();
    if (!note) {
      // 任务书要求「完成时填 evidence 说明」：前端先拦一次，避免落一条空证据。
      toast.error('请填写完成说明（会写入 evidence.note）');
      return;
    }
    setCompleteSubmitting(true);
    try {
      const updated = await completeMilestone(id, milestone.id, {
        evidence_type: 'E6',
        objective: completeObjective,
        note,
      });
      const evidence = readEvidence(updated.evidence);
      toast.success(
        `里程碑「${updated.title}」已完成${
          evidence.weight !== null ? `（E6 权重 ${evidence.weight}）` : ''
        }`,
      );
      setCompletingId(null);
      setCompleteNote('');
      setCompleteObjective(true);
      reloadAll();
    } catch (error) {
      toast.error(describeError(error, '完成里程碑失败'));
    } finally {
      setCompleteSubmitting(false);
    }
  };

  const openEdit = (milestone: Milestone): void => {
    setEditingId(milestone.id);
    setEditTitle(milestone.title);
    setEditDate(isoToDateInput(milestone.target_date));
    setCompletingId(null);
  };

  const handleSaveEdit = async (milestone: Milestone): Promise<void> => {
    const cleanTitle = editTitle.trim();
    if (!cleanTitle) {
      toast.error('里程碑标题不能为空');
      return;
    }
    setEditSubmitting(true);
    try {
      const iso = dateInputToIso(editDate);
      // 日期清空时用显式开关（传 null 在 exclude_unset 语义下 = 不改）。
      await updateMilestone(
        id,
        milestone.id,
        iso === null
          ? { title: cleanTitle, clear_target_date: true }
          : { title: cleanTitle, target_date: iso },
      );
      toast.success('里程碑已更新');
      setEditingId(null);
      reloadAll();
    } catch (error) {
      toast.error(describeError(error, '更新里程碑失败'));
    } finally {
      setEditSubmitting(false);
    }
  };

  const handleStatus = async (next: ProjectStatus): Promise<void> => {
    setPendingStatus(next);
    try {
      await updateProject(id, { status: next });
      toast.success(
        next === 'completed'
          ? '项目已标记完成'
          : next === 'archived'
            ? '项目已归档（终态）'
            : '项目已重新打开',
      );
      setConfirmArchive(false);
      reloadAll();
    } catch (error) {
      // 非法迁移返回 409 invalid_status_transition，toast 里带 code。
      toast.error(describeError(error, '更新项目状态失败'));
    } finally {
      setPendingStatus(null);
    }
  };

  const handleDelete = async (): Promise<void> => {
    setDeleting(true);
    try {
      await deleteProject(id);
      toast.success('项目已删除（里程碑与证据一并删除）');
      navigate('/projects');
    } catch (error) {
      toast.error(describeError(error, '删除项目失败'));
    } finally {
      setDeleting(false);
    }
  };

  // ------------------------------------------------------------------ 非法 id
  if (!validId) {
    return (
      <div className="page">
        <header className="page__header">
          <div>
            <h1 className="page__title">项目详情</h1>
            <p className="page__subtitle">需要合法的项目 id 才能加载详情。</p>
          </div>
        </header>
        <section className="card">
          <p className="notice notice--danger">
            项目 id 不合法：<code>{id || '(空)'}</code> 不是 UUID，后端路径参数会直接
            422，因此这里不发起请求。
          </p>
          <div className="row pj-gap-top">
            <Link to="/projects" className="btn btn--ghost">
              返回项目列表
            </Link>
          </div>
        </section>
      </div>
    );
  }

  const statusMeta = data ? projectStatusMeta(data.status) : null;
  const typeMeta = data ? projectTypeMeta(data.project_type) : null;
  const summaryData = summary.data;

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">{data?.title ?? '项目详情'}</h1>
          <p className="page__subtitle">
            {data
              ? `创建于 ${formatDateTime(data.created_at)} · 最近更新 ${formatDateTime(data.updated_at)}`
              : '项目信息、里程碑与 E6 证据。'}
          </p>
        </div>
        <div className="row">
          <Link to="/projects" className="btn btn--ghost">
            返回列表
          </Link>
          <button type="button" className="btn btn--ghost" onClick={reloadAll}>
            刷新
          </button>
        </div>
      </header>

      {/* 写操作后会 reload：已有数据时不清空页面，避免整页闪一下。 */}
      {project.loading && data === null ? <LoadingBlock label="加载项目…" /> : null}

      {!project.loading && project.error ? (
        <section className="card">
          <ErrorState
            error={project.error}
            title="项目加载失败"
            onRetry={project.reload}
            hint="GET /projects/{id}：项目不存在或不属于当前 space 时统一返回 404。"
          />
          <div className="row pj-gap-top">
            <Link to="/projects" className="btn btn--ghost">
              返回项目列表
            </Link>
          </div>
        </section>
      ) : null}

      {data ? (
        <>
          <section className="card">
            <div className="card__header">
              <h2 className="card__title">项目信息</h2>
              <div className="row">
                {statusMeta ? (
                  <span className={`badge badge--${statusMeta.tone}`}>{statusMeta.label}</span>
                ) : null}
                {typeMeta ? (
                  <span className={`badge badge--${typeMeta.tone}`}>{typeMeta.label}</span>
                ) : null}
              </div>
            </div>

            {data.description ? (
              <p className="pj-detail__desc">{data.description}</p>
            ) : (
              <p className="muted">没有填写描述。</p>
            )}

            <dl className="pj-facts">
              <div>
                <dt>状态</dt>
                <dd>{statusMeta?.label ?? data.status}</dd>
              </div>
              <div>
                <dt>类型</dt>
                <dd>{typeMeta?.label ?? data.project_type}</dd>
              </div>
              <div>
                <dt>开始</dt>
                <dd>{formatDate(data.started_at)}</dd>
              </div>
              <div>
                <dt>完成</dt>
                <dd>{formatDate(data.completed_at)}</dd>
              </div>
              <div>
                <dt>里程碑</dt>
                <dd>{formatCounts(data.milestones_completed, data.milestones_total)}</dd>
              </div>
            </dl>

            {data.github_url ? (
              <p className="pj-detail__repo">
                仓库：
                <a href={data.github_url} target="_blank" rel="noreferrer">
                  {data.github_url}
                </a>
              </p>
            ) : null}

            {!canEdit ? (
              <p className="notice notice--warn pj-readonly">
                只读视图：该项目的写操作（PATCH / DELETE / 里程碑）只允许创建者或平台管理员，
                后端会返回 403 <code>project_forbidden</code>。
              </p>
            ) : (
              <div className="row pj-actions">
                {data.status === 'active' ? (
                  <button
                    type="button"
                    className="btn btn--primary btn--sm"
                    disabled={pendingStatus !== null}
                    onClick={() => void handleStatus('completed')}
                  >
                    {pendingStatus === 'completed' ? '提交中…' : '标记完成'}
                  </button>
                ) : null}

                {data.status === 'completed' ? (
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    disabled={pendingStatus !== null}
                    onClick={() => void handleStatus('active')}
                  >
                    {pendingStatus === 'active' ? '提交中…' : '重新打开'}
                  </button>
                ) : null}

                {data.status !== 'archived' ? (
                  confirmArchive ? (
                    <>
                      <button
                        type="button"
                        className="btn btn--danger btn--sm"
                        disabled={pendingStatus !== null}
                        onClick={() => void handleStatus('archived')}
                      >
                        {pendingStatus === 'archived' ? '归档中…' : '确认归档（终态）'}
                      </button>
                      <button
                        type="button"
                        className="btn btn--ghost btn--sm"
                        disabled={pendingStatus !== null}
                        onClick={() => setConfirmArchive(false)}
                      >
                        取消
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      onClick={() => setConfirmArchive(true)}
                    >
                      归档
                    </button>
                  )
                ) : (
                  <span className="muted">已归档：状态为终态，不可再变更。</span>
                )}
              </div>
            )}
          </section>

          <section className="card">
            <div className="card__header">
              <h2 className="card__title">项目概览</h2>
              <span className="muted mono">GET /projects/{'{id}'}/summary</span>
            </div>

            {summary.loading && summaryData === null ? (
              <LoadingBlock label="加载概览…" />
            ) : null}

            {!summary.loading && summary.error ? (
              <ErrorState
                error={summary.error}
                title="概览加载失败"
                onRetry={summary.reload}
                hint="概览只读；失败不影响下面的里程碑操作。"
              />
            ) : null}

            {!summary.error && summaryData ? (
              <div className="pj-summary">
                <div className="pj-summary__head">
                  <div>
                    <span className="pj-summary__value">
                      {formatPercent(summaryData.progress)}
                    </span>
                    <span className="pj-summary__caption">
                      里程碑 {formatCounts(summaryData.milestones_completed, summaryData.milestones_total)}
                      {' · '}待完成 {summaryData.milestones_pending}
                    </span>
                  </div>
                  {summaryData.status !== data.status ? (
                    <span className="badge badge--sky badge--sm">概览状态已变化，可刷新</span>
                  ) : null}
                </div>

                <span
                  className="pj-progress__track pj-summary__bar"
                  role="progressbar"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(clampRatio(summaryData.progress) * 100)}
                  aria-label="项目进度"
                >
                  <span
                    className="pj-progress__fill"
                    style={{ width: `${Math.round(clampRatio(summaryData.progress) * 100)}%` }}
                  />
                </span>

                <dl className="pj-facts">
                  <div>
                    <dt>里程碑</dt>
                    <dd>{summaryData.milestones_total} 个</dd>
                  </div>
                  <div>
                    <dt>已完成</dt>
                    <dd>{summaryData.milestones_completed} 个</dd>
                  </div>
                  <div>
                    <dt>待完成</dt>
                    <dd>{summaryData.milestones_pending} 个</dd>
                  </div>
                  <div>
                    <dt>E6 证据</dt>
                    <dd>{evidenceCountsLabel(summaryData.evidence_counts)}</dd>
                  </div>
                  <div>
                    <dt>最近完成</dt>
                    <dd>{formatDateTime(summaryData.last_milestone_completed_at)}</dd>
                  </div>
                  <div>
                    <dt>开始</dt>
                    <dd>{formatDate(summaryData.started_at)}</dd>
                  </div>
                  <div>
                    <dt>完成</dt>
                    <dd>{formatDate(summaryData.completed_at)}</dd>
                  </div>
                </dl>

                {summaryData.next_milestone ? (
                  <p className="pj-summary__next">
                    下一个里程碑：
                    <strong>{summaryData.next_milestone.title}</strong>
                    <span className="muted">
                      （目标 {formatDate(summaryData.next_milestone.target_date)}）
                    </span>
                  </p>
                ) : (
                  <p className="muted">没有待完成的里程碑。</p>
                )}
              </div>
            ) : null}

            {!summary.loading && !summary.error && summaryData === null ? (
              <EmptyState
                compact
                glyph="📈"
                title="暂无概览数据"
                description="后端未返回 summary，可稍后重试。"
                action={
                  <button type="button" className="btn btn--ghost btn--sm" onClick={summary.reload}>
                    重试
                  </button>
                }
              />
            ) : null}
          </section>

          <section className="card">
            <div className="card__header">
              <h2 className="card__title">里程碑</h2>
              <div className="row">
                <span className="muted">
                  共 {milestoneList.length} 个 · 已完成 {completedCount}
                </span>
                <span className="muted mono">/projects/{'{id}'}/milestones</span>
              </div>
            </div>

            {canEdit ? (
              <form
                className="pj-form"
                onSubmit={(event) => void handleCreateMilestone(event)}
              >
                <div className="field pj-form__wide">
                  <label htmlFor="pj-ms-title">里程碑标题</label>
                  <input
                    id="pj-ms-title"
                    className="input"
                    placeholder="例如：完成登录与鉴权，并通过 10 个用例"
                    value={mTitle}
                    maxLength={200}
                    disabled={mSubmitting}
                    onChange={(event) => setMTitle(event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="pj-ms-date">目标日期（可选）</label>
                  <input
                    id="pj-ms-date"
                    className="input"
                    type="date"
                    value={mDate}
                    disabled={mSubmitting}
                    onChange={(event) => setMDate(event.target.value)}
                  />
                </div>
                <div className="field pj-form__wide">
                  <label htmlFor="pj-ms-desc">说明（可选）</label>
                  <textarea
                    id="pj-ms-desc"
                    className="textarea pj-textarea"
                    placeholder="这个节点的验收标准是什么？"
                    value={mDescription}
                    maxLength={8000}
                    disabled={mSubmitting}
                    onChange={(event) => setMDescription(event.target.value)}
                  />
                </div>
                <div className="pj-form__actions">
                  <button
                    type="submit"
                    className="btn btn--primary"
                    disabled={mSubmitting || !mTitle.trim()}
                  >
                    {mSubmitting ? '添加中…' : '添加里程碑'}
                  </button>
                  <span className="muted pj-form__hint">
                    order 省略时后端追加到末尾；同一项目内 order 唯一。
                  </span>
                </div>
              </form>
            ) : null}

            {milestones.loading && milestoneList.length === 0 ? (
              <LoadingBlock label="加载里程碑…" />
            ) : null}

            {!milestones.loading && milestones.error ? (
              <ErrorState
                error={milestones.error}
                title="里程碑加载失败"
                onRetry={milestones.reload}
                hint="GET /projects/{id}/milestones 需要 space 身份。"
              />
            ) : null}

            {!milestones.loading && !milestones.error && milestoneList.length === 0 ? (
              <EmptyState
                glyph="🧩"
                title="还没有里程碑"
                description="把项目拆成 3～6 个可验证的节点；完成每个节点时记录 E6 证据，进度才会真实增长。"
                action={
                  canEdit
                    ? undefined
                    : <span className="muted">当前账号不是创建者，无法添加里程碑。</span>
                }
              />
            ) : null}

            {milestoneList.length > 0 ? (
              <ul className="pj-milestones">
                {milestoneList.map((milestone) => {
                  const ms = milestoneStatusMeta(milestone.status);
                  const done = milestone.status === 'completed';
                  const evidence = readEvidence(milestone.evidence);
                  const steps = stepRecordsLabel(evidence.stepRecords);
                  return (
                    <li
                      key={milestone.id}
                      className={`pj-ms${done ? ' pj-ms--done' : ''}`}
                    >
                      <div className="pj-ms__head">
                        <span className={`badge badge--${ms.tone} badge--sm`}>{ms.label}</span>
                        <span className="pj-ms__order">#{milestone.order + 1}</span>
                        <span className="pj-ms__title">{milestone.title}</span>
                        <span className="pj-ms__date">
                          目标 {formatDate(milestone.target_date)}
                        </span>
                      </div>

                      {milestone.description ? (
                        <p className="pj-ms__desc">{milestone.description}</p>
                      ) : null}

                      {done ? (
                        <div className="pj-ms__evidence">
                          <p className="pj-ms__evidence-label">E6 证据</p>
                          <p className="pj-ms__evidence-note">
                            {evidence.note ?? '未填写完成说明'}
                          </p>
                          <p className="pj-ms__evidence-meta">
                            {evidence.weight !== null ? `权重 ${evidence.weight}` : '权重未记录'}
                            {evidence.objective === null
                              ? ''
                              : evidence.objective
                                ? ' · 客观判分'
                                : ' · 主观自评'}
                            {' · 完成于 '}
                            {formatDateTime(milestone.completed_at)}
                          </p>
                          {steps ? (
                            <p className="pj-ms__evidence-steps mono">{steps}</p>
                          ) : null}
                        </div>
                      ) : null}

                      {!done && canEdit ? (
                        <div className="pj-ms__actions">
                          <button
                            type="button"
                            className="btn btn--primary btn--sm"
                            onClick={() => openComplete(milestone)}
                          >
                            完成
                          </button>
                          <button
                            type="button"
                            className="btn btn--ghost btn--sm"
                            onClick={() => openEdit(milestone)}
                          >
                            编辑
                          </button>
                        </div>
                      ) : null}

                      {!done && completingId === milestone.id ? (
                        <form
                          className="pj-inline"
                          onSubmit={(event) => {
                            event.preventDefault();
                            void handleComplete(milestone);
                          }}
                        >
                          <div className="field">
                            <label htmlFor={`pj-note-${milestone.id}`}>
                              完成说明（写入 evidence.note）
                            </label>
                            <textarea
                              id={`pj-note-${milestone.id}`}
                              className="textarea pj-textarea"
                              placeholder="交付了什么、怎么验证的、还有哪些遗留问题…"
                              value={completeNote}
                              maxLength={2000}
                              disabled={completeSubmitting}
                              onChange={(event) => setCompleteNote(event.target.value)}
                            />
                            <span className="field__hint">
                              必填，最长 2000 字符；会作为 E6 证据的说明保存。
                            </span>
                          </div>

                          <label className="checkbox">
                            <input
                              type="checkbox"
                              checked={completeObjective}
                              disabled={completeSubmitting}
                              onChange={(event) => setCompleteObjective(event.target.checked)}
                            />
                            <span>
                              已通过客观判分（objective=true → 权重 0.85；取消则按主观自评 0.60）
                            </span>
                          </label>

                          <div className="row">
                            <button
                              type="submit"
                              className="btn btn--primary btn--sm"
                              disabled={completeSubmitting || !completeNote.trim()}
                            >
                              {completeSubmitting ? '提交中…' : '确认完成'}
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--sm"
                              disabled={completeSubmitting}
                              onClick={() => setCompletingId(null)}
                            >
                              取消
                            </button>
                          </div>
                        </form>
                      ) : null}

                      {editingId === milestone.id ? (
                        <form
                          className="pj-inline"
                          onSubmit={(event) => {
                            event.preventDefault();
                            void handleSaveEdit(milestone);
                          }}
                        >
                          <div className="field">
                            <label htmlFor={`pj-edit-title-${milestone.id}`}>标题</label>
                            <input
                              id={`pj-edit-title-${milestone.id}`}
                              className="input"
                              value={editTitle}
                              maxLength={200}
                              disabled={editSubmitting}
                              onChange={(event) => setEditTitle(event.target.value)}
                            />
                          </div>
                          <div className="field">
                            <label htmlFor={`pj-edit-date-${milestone.id}`}>
                              目标日期（留空 = 清除）
                            </label>
                            <input
                              id={`pj-edit-date-${milestone.id}`}
                              className="input"
                              type="date"
                              value={editDate}
                              disabled={editSubmitting}
                              onChange={(event) => setEditDate(event.target.value)}
                            />
                          </div>
                          <div className="row">
                            <button
                              type="submit"
                              className="btn btn--primary btn--sm"
                              disabled={editSubmitting || !editTitle.trim()}
                            >
                              {editSubmitting ? '保存中…' : '保存'}
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--sm"
                              disabled={editSubmitting}
                              onClick={() => setEditingId(null)}
                            >
                              取消
                            </button>
                          </div>
                        </form>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </section>

          {canEdit ? (
            <section className="card pj-danger">
              <div className="card__header">
                <h2 className="card__title">危险操作</h2>
                <span className="muted mono">DELETE /projects/{'{id}'}</span>
              </div>
              <p className="muted">
                删除项目会级联删除全部里程碑与 E6 证据，且不可恢复；只想收尾请用「归档」。
              </p>
              <div className="row pj-gap-top">
                {confirmDelete ? (
                  <>
                    <button
                      type="button"
                      className="btn btn--danger btn--sm"
                      disabled={deleting}
                      onClick={() => void handleDelete()}
                    >
                      {deleting ? '删除中…' : '确认删除项目'}
                    </button>
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      disabled={deleting}
                      onClick={() => setConfirmDelete(false)}
                    >
                      取消
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    onClick={() => setConfirmDelete(true)}
                  >
                    删除项目
                  </button>
                )}
              </div>
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}