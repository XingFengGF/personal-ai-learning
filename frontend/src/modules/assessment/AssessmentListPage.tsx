import { useMemo, useRef, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import {
  createAssessment,
  listAssessments,
} from './api';
import type {
  Assessment,
  AssessmentKind,
  AssessmentStatus,
} from './api';
import {
  formatMoment,
  isSubmittedStatus,
  kindMeta,
  scoreText,
  statusMeta,
} from './format';
import './assessment.css';

const KIND_OPTIONS: ReadonlyArray<{ value: AssessmentKind; label: string; hint: string }> = [
  { value: 'capability', label: '能力测评', hint: '10 题 · 不限时' },
  { value: 'mock_exam', label: '模拟考试', hint: '20 题 · 默认 90 分钟' },
];

const STATUS_FILTERS: ReadonlyArray<{ value: AssessmentStatus | ''; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'draft', label: '未开始' },
  { value: 'active', label: '进行中' },
  { value: 'submitted', label: '已交卷' },
  { value: 'graded', label: '已判分' },
];

const KIND_FILTERS: ReadonlyArray<{ value: AssessmentKind | ''; label: string }> = [
  { value: '', label: '全部类型' },
  { value: 'capability', label: '能力测评' },
  { value: 'mock_exam', label: '模拟考试' },
];

/** 列表项的最大分值：优先 ``config.total_score``，缺失时退化到题数。 */
function maxScoreOf(assessment: Assessment): number {
  const raw = assessment.config['total_score'];
  if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) return raw;
  return assessment.question_count;
}

/** 列表页：``/assessment``。 */
export default function AssessmentListPage(): ReactElement {
  const navigate = useNavigate();
  const toast = useToast();
  const { currentSpaceId } = useAuth();

  const [kindFilter, setKindFilter] = useState<AssessmentKind | ''>('');
  const [statusFilter, setStatusFilter] = useState<AssessmentStatus | ''>('');
  const list = useAsyncData(
    () => listAssessments({ kind: kindFilter, status: statusFilter }),
    [currentSpaceId, kindFilter, statusFilter],
  );

  const [kind, setKind] = useState<AssessmentKind>('capability');
  const [title, setTitle] = useState('');
  const [subject, setSubject] = useState('');
  const [timeLimit, setTimeLimit] = useState('90');
  const [creating, setCreating] = useState(false);
  const titleRef = useRef<HTMLInputElement | null>(null);

  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const selectedKind = useMemo(() => kindMeta(kind), [kind]);

  const handleCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (creating) return;

    const parsedLimit = Number.parseInt(timeLimit, 10);
    const payload = {
      kind,
      ...(title.trim() ? { title: title.trim() } : {}),
      ...(subject.trim() ? { subject: subject.trim() } : {}),
      ...(kind === 'mock_exam' && Number.isFinite(parsedLimit)
        ? { time_limit_minutes: parsedLimit }
        : {}),
    };

    setCreating(true);
    try {
      const created = await createAssessment(payload);
      toast.success(`已创建「${created.title}」，共 ${created.question_count} 题，去点「开始测评」。`);
      setTitle('');
      navigate(`/assessment/${created.assessment_id}`);
    } catch (error) {
      // displayMessage 会带上后端错误 code（例如 empty_question_bank），便于排障。
      toast.error(
        error instanceof ApiError
          ? `创建失败：${error.displayMessage}`
          : '创建失败：未知错误，请稍后重试。',
      );
    } finally {
      setCreating(false);
    }
  };

  const reload = (): void => list.reload();

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">测评</h1>
          <p className="page__subtitle">
            能力测评（10 题 · 不限时）与模拟考试（20 题 · 倒计时）。交卷后由后端统一判分、写证据并生成报告；
            报告里的掌握度是 <strong>provisional</strong> 的规则值，不代表最终能力结论。
          </p>
        </div>
        <button type="button" className="btn btn--ghost" onClick={reload} disabled={list.loading}>
          刷新
        </button>
      </header>

      <section className="card">
        <div className="card__header">
          <div>
            <h2 className="card__title">新建测评</h2>
            <p className="card__subtitle">{selectedKind.description}</p>
          </div>
        </div>

        <form className="assessment-create" onSubmit={handleCreate}>
          <div className="field">
            <span className="field__label">类型</span>
            <div className="assessment-segmented" role="group" aria-label="测评类型">
              {KIND_OPTIONS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  className={`assessment-segmented__btn${
                    kind === option.value ? ' assessment-segmented__btn--active' : ''
                  }`}
                  aria-pressed={kind === option.value}
                  onClick={() => setKind(option.value)}
                  disabled={creating}
                >
                  <strong>{option.label}</strong>
                  <span className="muted">{option.hint}</span>
                </button>
              ))}
            </div>
          </div>

          <div className="field">
            <label htmlFor="assessment-title">标题（可选）</label>
            <input
              id="assessment-title"
              ref={titleRef}
              className="input"
              value={title}
              maxLength={200}
              placeholder={kind === 'capability' ? '例如：十月能力测评' : '例如：期中模拟卷'}
              onChange={(event) => setTitle(event.target.value)}
              disabled={creating}
            />
          </div>

          <div className="field">
            <label htmlFor="assessment-subject">学科（可选）</label>
            <input
              id="assessment-subject"
              className="input"
              value={subject}
              maxLength={64}
              placeholder="留空表示按学段选题，例如：math"
              onChange={(event) => setSubject(event.target.value)}
              disabled={creating}
            />
            <p className="field__hint">
              模拟考试会按「学段 + 学科」圈题；能力测评留空表示按学段题库抽题。
            </p>
          </div>

          {kind === 'mock_exam' ? (
            <div className="field">
              <label htmlFor="assessment-limit">时限（分钟）</label>
              <input
                id="assessment-limit"
                className="input"
                type="number"
                min={1}
                max={600}
                value={timeLimit}
                onChange={(event) => setTimeLimit(event.target.value)}
                disabled={creating}
              />
              <p className="field__hint">1–600 分钟；默认 90。开始作答后倒计时不可暂停。</p>
            </div>
          ) : null}

          <div className="assessment-create__actions">
            <button type="submit" className="btn btn--primary" disabled={creating}>
              {creating ? '创建中…' : '创建并进入'}
            </button>
            <span className="muted">创建后状态为「未开始」，进入页面再点开始。</span>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card__header">
          <div>
            <h2 className="card__title">我的测评</h2>
            <p className="card__subtitle">共 {total} 条 · 只显示本人 + 当前空间的数据</p>
          </div>
          <div className="assessment-filters">
            <label className="assessment-filter">
              <span className="muted">类型</span>
              <select
                className="select"
                value={kindFilter}
                onChange={(event) => setKindFilter(event.target.value as AssessmentKind | '')}
              >
                {KIND_FILTERS.map((option) => (
                  <option key={option.value || 'all'} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="assessment-filter">
              <span className="muted">状态</span>
              <select
                className="select"
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value as AssessmentStatus | '')}
              >
                {STATUS_FILTERS.map((option) => (
                  <option key={option.value || 'all'} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        {list.loading ? <LoadingBlock label="加载测评列表…" /> : null}

        {!list.loading && list.error ? (
          <ErrorState
            error={list.error}
            title="测评列表加载失败"
            onRetry={reload}
            hint={
              list.error.status === 404
                ? '后端 assessment 模块可能未启用（GET /api/v1/assessment）。'
                : '确认后端已启动，且当前账号已加入一个空间。'
            }
          />
        ) : null}

        {!list.loading && !list.error && items.length === 0 ? (
          <EmptyState
            glyph="📝"
            title={kindFilter || statusFilter ? '当前筛选下没有测评' : '还没有测评'}
            description={
              kindFilter || statusFilter
                ? '换一个类型/状态试试，或清空筛选。'
                : '用上方表单创建第一次能力测评：10 道题，不限时，交卷后生成报告。'
            }
            action={
              kindFilter || statusFilter ? (
                <button
                  type="button"
                  className="btn btn--ghost"
                  onClick={() => {
                    setKindFilter('');
                    setStatusFilter('');
                  }}
                >
                  清空筛选
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn--primary"
                  onClick={() => {
                    setKind('capability');
                    titleRef.current?.focus();
                  }}
                >
                  创建能力测评
                </button>
              )
            }
          />
        ) : null}

        {items.length > 0 ? (
          <ul className="assessment-list">
            {items.map((assessment) => {
              const kindInfo = kindMeta(assessment.kind);
              const statusInfo = statusMeta(assessment.status);
              const submitted = isSubmittedStatus(assessment.status);
              const percent =
                assessment.question_count > 0
                  ? Math.round((assessment.answered_count / assessment.question_count) * 100)
                  : 0;
              const maxScore = maxScoreOf(assessment);
              return (
                <li key={assessment.assessment_id} className="assessment-row">
                  <div className="assessment-row__main">
                    <div className="assessment-row__title">
                      <strong>{assessment.title}</strong>
                      <span className={`badge badge--${kindInfo.tone} badge--sm`}>{kindInfo.label}</span>
                      <span className={`badge badge--${statusInfo.tone} badge--sm`} title={statusInfo.hint}>
                        {statusInfo.label}
                      </span>
                    </div>
                    <div className="assessment-row__meta">
                      <span>学段 {assessment.stage_tag}</span>
                      <span>学科 {assessment.subject}</span>
                      <span>
                        题数 {assessment.question_count} · 已答 {assessment.answered_count}
                      </span>
                      <span>创建 {formatMoment(assessment.created_at)}</span>
                      {assessment.deadline_at ? <span>截止 {formatMoment(assessment.deadline_at)}</span> : null}
                    </div>
                    <div className="assessment-progress" aria-hidden="true">
                      <span className="assessment-progress__fill" style={{ width: `${percent}%` }} />
                    </div>
                  </div>

                  <div className="assessment-row__side">
                    {submitted ? (
                      <div className="assessment-row__score">
                        <span className="assessment-row__score-value">
                          {scoreText(assessment.score)}
                        </span>
                        <span className="muted">/ {scoreText(maxScore)} 分</span>
                      </div>
                    ) : (
                      <span className="muted">
                        {assessment.status === 'draft' ? '未开始' : `${percent}% 进度`}
                      </span>
                    )}
                    <div className="assessment-row__actions">
                      <Link className="btn btn--sm btn--primary" to={`/assessment/${assessment.assessment_id}`}>
                        {assessment.status === 'draft'
                          ? '进入 / 开始'
                          : assessment.status === 'active'
                            ? '继续作答'
                            : '查看详情'}
                      </Link>
                      {submitted ? (
                        <Link
                          className="btn btn--sm btn--ghost"
                          to={`/assessment/${assessment.assessment_id}/report`}
                        >
                          报告
                        </Link>
                      ) : null}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}
      </section>
    </div>
  );
}