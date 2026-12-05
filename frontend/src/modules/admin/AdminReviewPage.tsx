import { useMemo, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { listAdminUsers, listContributions, reviewContribution } from './api';
import type { Contribution, ReviewPayload } from './api';
import { AdminGate } from './AdminGate';
import { AdminModal } from './AdminModal';
import {
  contributionPreview,
  contributionPreviewSource,
  contributionStatusLabel,
  contributionStatusTone,
  formatDateTime,
  piiState,
  shortId,
} from './format';
import './admin.css';

/** 后端 `GET /questions/contributions` 一次最多 200；审核场景 100 条足够。 */
const LIST_LIMIT = 100;

const STATUS_TABS: ReadonlyArray<{ value: 'pending' | 'approved' | 'rejected' | 'all'; label: string }> = [
  { value: 'pending', label: '待审核' },
  { value: 'approved', label: '已通过' },
  { value: 'rejected', label: '已拒绝' },
  { value: 'all', label: '全部' },
];

/** 后端 `question_type` 是自由字符串，这里给题库里常见的几个做提示。 */
const QUESTION_TYPE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'choice', label: '选择（choice）' },
  { value: 'fill', label: '填空（fill）' },
  { value: 'simple_calc', label: '简单计算（simple_calc）' },
  { value: 'complex_calc', label: '综合计算（complex_calc）' },
  { value: 'proof', label: '证明（proof）' },
  { value: 'essay', label: '论述（essay）' },
];

type StatusFilter = (typeof STATUS_TABS)[number]['value'];

interface ApproveFormState {
  stem: string;
  subject: string;
  questionType: string;
  stageTag: string;
  difficulty: string;
  reason: string;
  independentEvidence: boolean;
}

interface ApproveDialogProps {
  contribution: Contribution;
  /** 当前空间的 stage_tag，作为「发布到哪个学段」的默认值。 */
  currentStage: string;
  submitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: ReviewPayload) => void;
}

/**
 * 通过审核弹窗：默认沿用原题，只有填了才会进 `edits`。
 *
 * 后端 `_coerce_publish_edits` 只认 `_PUBLISHABLE` 白名单字段（stem / subject /
 * question_type / stage_tag / difficulty / options / answer / ...），其余键被静默忽略。
 */
function ApproveDialog({
  contribution,
  currentStage,
  submitting,
  error,
  onClose,
  onSubmit,
}: ApproveDialogProps): ReactElement {
  const [form, setForm] = useState<ApproveFormState>({
    stem: '',
    subject: '',
    questionType: '',
    stageTag: contribution.target_stage_tag ?? currentStage,
    difficulty: '',
    reason: '',
    independentEvidence: false,
  });
  const [localError, setLocalError] = useState<string | null>(null);

  const patch = (next: Partial<ApproveFormState>): void => {
    setForm((previous) => ({ ...previous, ...next }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    setLocalError(null);

    const edits: Record<string, unknown> = {};
    const stem = form.stem.trim();
    if (stem) edits['stem'] = stem;
    const subject = form.subject.trim();
    if (subject) edits['subject'] = subject;
    if (form.questionType) edits['question_type'] = form.questionType;
    const stageTag = form.stageTag.trim();
    if (stageTag) edits['stage_tag'] = stageTag;
    const difficultyRaw = form.difficulty.trim();
    if (difficultyRaw) {
      const difficulty = Number(difficultyRaw);
      if (!Number.isFinite(difficulty) || difficulty < 0 || difficulty > 1) {
        setLocalError('difficulty 必须是 0 ~ 1 之间的数字（留空表示沿用原题）。');
        return;
      }
      edits['difficulty'] = difficulty;
    }
    if (!stageTag && !contribution.target_stage_tag) {
      setLocalError('发布公共题必须指定 stage_tag（当前空间学段未取到，请手动填写）。');
      return;
    }

    onSubmit({
      action: 'approve',
      ...(Object.keys(edits).length > 0 ? { edits } : {}),
      reason: form.reason.trim() ? form.reason.trim() : null,
      independent_evidence: form.independentEvidence,
    });
  };

  return (
    <AdminModal
      title="通过贡献审核"
      subtitle={`来源题 ${contribution.source_question_id}`}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn--ghost" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button
            type="submit"
            form="admin-approve-form"
            className="btn btn--primary"
            disabled={submitting}
          >
            {submitting ? '发布中…' : '通过并发布'}
          </button>
        </>
      }
    >
      <form id="admin-approve-form" className="admin-form" onSubmit={handleSubmit}>
        <div className="notice notice--warn" role="status">
          <p className="muted">
            通过后会把原题复制成一条 <code>public</code> 公共题。下面所有字段**留空即沿用原题**；
            题干在列表接口里不可见，需要改题干请先到题库确认原文。
          </p>
        </div>

        <div className="field">
          <label htmlFor="admin-approve-stem">题干（可编辑，留空沿用原题）</label>
          <textarea
            id="admin-approve-stem"
            className="textarea"
            rows={4}
            value={form.stem}
            placeholder="留空 = 使用原题题干"
            onChange={(event) => patch({ stem: event.target.value })}
          />
        </div>

        <div className="admin-form__grid">
          <div className="field">
            <label htmlFor="admin-approve-subject">学科 subject</label>
            <input
              id="admin-approve-subject"
              className="input"
              value={form.subject}
              placeholder="留空 = 沿用原题（如 math）"
              onChange={(event) => patch({ subject: event.target.value })}
            />
          </div>

          <div className="field">
            <label htmlFor="admin-approve-type">题型 question_type</label>
            <select
              id="admin-approve-type"
              className="select"
              value={form.questionType}
              onChange={(event) => patch({ questionType: event.target.value })}
            >
              <option value="">留空 = 沿用原题</option>
              {QUESTION_TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="admin-approve-stage">学段 stage_tag（发布必填）</label>
            <input
              id="admin-approve-stage"
              className="input"
              value={form.stageTag}
              placeholder="例如 middle / college"
              onChange={(event) => patch({ stageTag: event.target.value })}
            />
            <p className="field__hint">
              默认取贡献的 target_stage_tag，其次当前空间学段；必须是蛇形小写标签。
            </p>
          </div>

          <div className="field">
            <label htmlFor="admin-approve-difficulty">难度 difficulty（0 ~ 1）</label>
            <input
              id="admin-approve-difficulty"
              className="input"
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={form.difficulty}
              placeholder="留空 = 沿用原题"
              onChange={(event) => patch({ difficulty: event.target.value })}
            />
          </div>
        </div>

        <div className="field">
          <label htmlFor="admin-approve-reason">审核备注 reason（可选）</label>
          <input
            id="admin-approve-reason"
            className="input"
            value={form.reason}
            maxLength={500}
            placeholder="会写入 review_events"
            onChange={(event) => patch({ reason: event.target.value })}
          />
        </div>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={form.independentEvidence}
            onChange={(event) => patch({ independentEvidence: event.target.checked })}
          />
          已做独立验证（independent_evidence）——影响发布后的质量等级 quality_grade
        </label>

        {error || localError ? (
          <p className="field__error" role="alert">
            {localError ?? error}
          </p>
        ) : null}
      </form>
    </AdminModal>
  );
}

interface RejectDialogProps {
  contribution: Contribution;
  submitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: ReviewPayload) => void;
}

/** 拒绝弹窗：原因必填（后端允许 null，但产品要求写清楚，贡献者才知道怎么改）。 */
function RejectDialog({
  contribution,
  submitting,
  error,
  onClose,
  onSubmit,
}: RejectDialogProps): ReactElement {
  const [reason, setReason] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const trimmed = reason.trim();
    if (trimmed.length < 2) {
      setLocalError('请填写拒绝原因（至少 2 个字符），便于贡献者修改后重新提交。');
      return;
    }
    setLocalError(null);
    onSubmit({ action: 'reject', reason: trimmed });
  };

  return (
    <AdminModal
      title="拒绝贡献"
      subtitle={`来源题 ${contribution.source_question_id}`}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn--ghost" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button
            type="submit"
            form="admin-reject-form"
            className="btn btn--danger"
            disabled={submitting}
          >
            {submitting ? '提交中…' : '确认拒绝'}
          </button>
        </>
      }
    >
      <form id="admin-reject-form" className="admin-form" onSubmit={handleSubmit}>
        <p className="muted">
          拒绝后贡献状态变为 <code>rejected</code>，贡献者可以修改后重新提交（历史留在
          <code>question_review_events</code>）。
        </p>
        {contribution.submit_note ? (
          <p className="admin-reject__note">
            <span className="admin-contrib__label">提交说明</span>
            {contribution.submit_note}
          </p>
        ) : null}
        <div className="field">
          <label htmlFor="admin-reject-reason">拒绝原因（必填）</label>
          <textarea
            id="admin-reject-reason"
            className="textarea"
            rows={4}
            maxLength={1000}
            value={reason}
            placeholder="例如：题干表述不清、答案与解析不一致、疑似重复题…"
            onChange={(event) => setReason(event.target.value)}
          />
          <p className="field__hint">会写入 review_events.reason，并回显给贡献者。</p>
        </div>
        {error || localError ? (
          <p className="field__error" role="alert">
            {localError ?? error}
          </p>
        ) : null}
      </form>
    </AdminModal>
  );
}

function AdminReviewContent(): ReactElement {
  const { currentSpaceId, spaces } = useAuth();
  const toast = useToast();

  const [status, setStatus] = useState<StatusFilter>('pending');
  const [approveTarget, setApproveTarget] = useState<Contribution | null>(null);
  const [rejectTarget, setRejectTarget] = useState<Contribution | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);

  // 关键词固定为查询状态：切换 tab 重新拉取，操作成功后 reload。
  const contributions = useAsyncData(
    () => listContributions(status === 'all' ? null : status, LIST_LIMIT),
    [currentSpaceId, status],
  );

  // 提交人只有 user_id；用管理员用户列表映射成人名，失败不影响审核主流程。
  const users = useAsyncData(() => listAdminUsers(200), []);
  const userNames = useMemo(() => {
    const map = new Map<string, string>();
    for (const user of users.data ?? []) {
      map.set(user.user_id, user.display_name?.trim() || user.email);
    }
    return map;
  }, [users.data]);

  const currentStage =
    spaces.find((item) => item.space.space_id === currentSpaceId)?.space.stage_tag ?? '';

  const items = contributions.data?.items ?? [];
  const total = contributions.data?.total ?? 0;
  const listForbidden = contributions.error?.status === 403;

  const contributorLabel = (contribution: Contribution): string => {
    const name = userNames.get(contribution.contributor_user_id);
    if (name) return name;
    return `用户 ${shortId(contribution.contributor_user_id)}`;
  };

  const closeDialogs = (): void => {
    setApproveTarget(null);
    setRejectTarget(null);
    setDialogError(null);
  };

  async function submitReview(payload: ReviewPayload): Promise<void> {
    const target = approveTarget ?? rejectTarget;
    if (!target) return;

    setSubmitting(true);
    setDialogError(null);
    try {
      const result = await reviewContribution(target.contribution_id, payload);
      if (payload.action === 'approve') {
        toast.success(
          result.question
            ? `已通过并发布为公共题（${shortId(result.question.question_id)}）${
                result.idempotent ? ' · 幂等命中' : ''
              }`
            : '已通过审核。',
        );
      } else {
        toast.success('已拒绝该贡献。');
      }
      closeDialogs();
      contributions.reload();
    } catch (error) {
      if (error instanceof ApiError) {
        setDialogError(error.displayMessage);
        toast.error(error.displayMessage);
        if (error.status === 403) {
          // 权限在提交期间被收回：关闭弹窗，列表刷新后会展示 403 提示。
          closeDialogs();
          contributions.reload();
        } else if (error.status === 409) {
          // 已被别的管理员处理 / 已发布：刷新列表，避免重复操作。
          closeDialogs();
          contributions.reload();
        }
      } else {
        const message = error instanceof Error ? error.message : '审核失败，请稍后重试。';
        setDialogError(message);
        toast.error(message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">贡献审核</h1>
          <p className="page__subtitle">
            通过会把原题复制成公共题并可编辑字段；拒绝需填原因。列表接口只回传来源题 id，
            所以摘要优先取 <code>ai_preprocess.stem_preview</code>，其次提交说明。
          </p>
        </div>
        <button
          type="button"
          className="btn btn--ghost"
          onClick={contributions.reload}
          disabled={contributions.loading}
        >
          刷新
        </button>
      </header>

      <div className="admin-tabs" role="tablist" aria-label="贡献状态">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.value}
            type="button"
            role="tab"
            aria-selected={status === tab.value}
            className={`admin-tab${status === tab.value ? ' admin-tab--active' : ''}`}
            onClick={() => setStatus(tab.value)}
          >
            {tab.label}
          </button>
        ))}
        <span className="admin-tabs__count muted">
          共 <strong>{total}</strong> 条
          {contributions.loading ? ' · 加载中' : ''}
        </span>
      </div>

      {users.error ? (
        <p className="admin-inline-hint muted">
          提交人姓名映射不可用（<code>{users.error.code}</code>），列表降级显示用户短 id。
        </p>
      ) : null}

      <section className="card card--flush">
        {contributions.loading ? <LoadingBlock label="加载贡献列表…" /> : null}

        {!contributions.loading && contributions.error ? (
          listForbidden ? (
            <div className="admin-forbidden" role="alert">
              <span className="admin-gate__glyph" aria-hidden="true">
                🔒
              </span>
              <h2 className="admin-gate__title">需要管理员</h2>
              <p className="admin-gate__text">
                后端拒绝了贡献队列查询（HTTP 403 · <code>{contributions.error.code}</code>）。
                该接口只允许平台管理员（<code>platform_role = "admin"</code>）访问。
              </p>
              <p className="admin-gate__hint">{contributions.error.message}</p>
              <button type="button" className="btn btn--ghost" onClick={contributions.reload}>
                重试
              </button>
            </div>
          ) : (
            <div className="admin-section">
              <ErrorState
                error={contributions.error}
                title="贡献列表加载失败"
                onRetry={contributions.reload}
                hint="GET /questions/contributions 需要 space 上下文与平台管理员角色。"
              />
            </div>
          )
        ) : null}

        {!contributions.loading && !contributions.error && items.length === 0 ? (
          <EmptyState
            glyph="🧾"
            title={status === 'pending' ? '没有待审核的贡献' : '该状态下没有贡献记录'}
            description={
              status === 'pending'
                ? '贡献队列已清空。用户提交题目后会出现在这里。'
                : '切换上方的状态标签查看其他记录。'
            }
            action={
              status !== 'pending' ? (
                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  onClick={() => setStatus('pending')}
                >
                  回到待审核
                </button>
              ) : null
            }
          />
        ) : null}

        {items.length > 0 ? (
          <ul className="admin-contrib-list">
            {items.map((contribution) => {
              const pii = piiState(contribution);
              const previewSource = contributionPreviewSource(contribution);
              return (
                <li key={contribution.contribution_id} className="admin-contrib">
                  <div className="admin-contrib__main">
                    <div className="row">
                      <span
                        className={`badge badge--${contributionStatusTone(contribution.status)} badge--sm`}
                      >
                        {contributionStatusLabel(contribution.status)}
                      </span>
                      {pii.scrubbed ? (
                        <span className="badge badge--emerald badge--sm">PII 已清理</span>
                      ) : (
                        <span
                          className="badge badge--amber badge--sm"
                          title={`pii_findings: ${pii.findings.join(', ') || '未知'}`}
                        >
                          PII 未清理
                        </span>
                      )}
                      {contribution.target_stage_tag ? (
                        <span className="badge badge--outline badge--sm">
                          {contribution.target_stage_tag}
                        </span>
                      ) : null}
                      {contribution.published_question_id ? (
                        <span className="badge badge--sky badge--sm">
                          已发布 {shortId(contribution.published_question_id)}
                        </span>
                      ) : null}
                    </div>

                    <p className="admin-contrib__preview">
                      <span className="admin-contrib__label">
                        {previewSource === 'stem'
                          ? '题干摘要'
                          : previewSource === 'note'
                            ? '提交说明'
                            : '摘要'}
                      </span>
                      {contributionPreview(contribution)}
                    </p>

                    <p className="admin-contrib__meta">
                      提交人 <strong>{contributorLabel(contribution)}</strong> ·{' '}
                      {formatDateTime(contribution.created_at)} · 来源题{' '}
                      <code title={contribution.source_question_id}>
                        {shortId(contribution.source_question_id)}
                      </code>
                      {previewSource === 'stem' && contribution.submit_note
                        ? ` · 提交说明：${contribution.submit_note}`
                        : ''}
                    </p>
                  </div>

                  <div className="admin-contrib__actions">
                    {contribution.status === 'pending' ? (
                      <>
                        <button
                          type="button"
                          className="btn btn--primary btn--sm"
                          disabled={!pii.scrubbed}
                          title={
                            pii.scrubbed
                              ? '通过并发布为公共题'
                              : `PII 未清理（pii_findings: ${
                                  pii.findings.join(', ') || '未知'
                                }），后端会以 pii_not_scrubbed 拒绝发布`
                          }
                          onClick={() => {
                            setDialogError(null);
                            setApproveTarget(contribution);
                          }}
                        >
                          通过
                        </button>
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          onClick={() => {
                            setDialogError(null);
                            setRejectTarget(contribution);
                          }}
                        >
                          拒绝
                        </button>
                      </>
                    ) : (
                      <span className="muted admin-contrib__done">已处理</span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}

        {items.length > 0 && items.length < total ? (
          <p className="admin-list-foot muted">
            仅显示前 {items.length} 条（共 {total} 条）；用状态标签缩小范围或直接处理队列。
          </p>
        ) : null}
      </section>

      {approveTarget ? (
        <ApproveDialog
          contribution={approveTarget}
          currentStage={currentStage}
          submitting={submitting}
          error={dialogError}
          onClose={closeDialogs}
          onSubmit={(payload) => void submitReview(payload)}
        />
      ) : null}

      {rejectTarget ? (
        <RejectDialog
          contribution={rejectTarget}
          submitting={submitting}
          error={dialogError}
          onClose={closeDialogs}
          onSubmit={(payload) => void submitReview(payload)}
        />
      ) : null}
    </div>
  );
}

export default function AdminReviewPage(): ReactElement {
  return (
    <AdminGate>
      <AdminReviewContent />
    </AdminGate>
  );
}