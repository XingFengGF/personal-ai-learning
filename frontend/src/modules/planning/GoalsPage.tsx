import { useMemo, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { archiveGoal, createGoal, listGoals, listPlans } from './api';
import {
  describeError,
  formatDate,
  formatDateRange,
  goalStatusMeta,
  goalTypeMeta,
  GOAL_TYPE_OPTIONS,
  planStatusMeta,
  priorityMeta,
} from './format';
import type { Goal, Plan } from './types';
import './planning.css';

const STATUS_FILTERS = [
  { value: '', label: '全部状态' },
  { value: 'active', label: '进行中' },
  { value: 'achieved', label: '已达成' },
  { value: 'archived', label: '已归档' },
] as const;

/** ``/planning/goals``：目标列表（类型 / 状态 / 优先级）、新建、归档、展开关联计划。 */
export default function GoalsPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const toast = useToast();

  const goals = useAsyncData(listGoals, [currentSpaceId]);
  const plans = useAsyncData(listPlans, [currentSpaceId]);

  const [statusFilter, setStatusFilter] = useState('');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [goalType, setGoalType] = useState('short');
  const [priority, setPriority] = useState('3');
  const [targetDate, setTargetDate] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [confirmArchiveId, setConfirmArchiveId] = useState<string | null>(null);
  const [archivingId, setArchivingId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const allGoals = goals.data ?? [];
  const visibleGoals = useMemo(
    () => (statusFilter ? allGoals.filter((goal) => goal.status === statusFilter) : allGoals),
    [allGoals, statusFilter],
  );

  /** goal_id → 关联计划（一次取全量计划，在前端分组，避免每个目标各发一次请求）。 */
  const plansByGoal = useMemo(() => {
    const map = new Map<string, Plan[]>();
    for (const plan of plans.data ?? []) {
      if (!plan.goal_id) continue;
      const bucket = map.get(plan.goal_id);
      if (bucket) bucket.push(plan);
      else map.set(plan.goal_id, [plan]);
    }
    return map;
  }, [plans.data]);

  const handleCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      toast.error('目标标题不能为空');
      return;
    }
    const priorityNumber = Number(priority);
    if (!Number.isInteger(priorityNumber) || priorityNumber < 1 || priorityNumber > 5) {
      toast.error('优先级必须是 1～5 的整数');
      return;
    }
    setSubmitting(true);
    try {
      await createGoal({
        title: cleanTitle,
        description: description.trim(),
        goal_type: goalType,
        priority: priorityNumber,
        target_date: targetDate.trim() ? targetDate : null,
      });
      toast.success(`目标「${cleanTitle}」已创建`);
      setTitle('');
      setDescription('');
      setTargetDate('');
      goals.reload();
    } catch (error) {
      // 422：Pydantic 校验失败，toast 里带后端 code 与字段明细。
      toast.error(describeError(error, '创建目标失败'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleArchive = async (goal: Goal): Promise<void> => {
    setArchivingId(goal.id);
    try {
      await archiveGoal(goal.id);
      toast.success(`已归档「${goal.title}」`);
      setConfirmArchiveId(null);
      goals.reload();
    } catch (error) {
      toast.error(describeError(error, '归档目标失败'));
    } finally {
      setArchivingId(null);
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">目标</h1>
          <p className="page__subtitle">
            目标分长期 / 阶段 / 短期，priority 1 最高、5 最低；归档是软删除（status=archived），
            不会影响已关联的计划与任务。
          </p>
        </div>
        <div className="row">
          <Link to="/planning" className="btn btn--ghost">
            返回概览
          </Link>
          <Link to="/planning/plans" className="btn btn--primary">
            新建计划
          </Link>
        </div>
      </header>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">新建目标</h2>
          <span className="muted">POST /planning/goals</span>
        </div>
        <form className="pl-form" onSubmit={(event) => void handleCreate(event)}>
          <div className="field pl-form__wide">
            <label htmlFor="pl-goal-title">标题</label>
            <input
              id="pl-goal-title"
              className="input"
              placeholder="例如：三个月内通过六级"
              value={title}
              maxLength={300}
              disabled={submitting}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="pl-goal-type">类型</label>
            <select
              id="pl-goal-type"
              className="select"
              value={goalType}
              disabled={submitting}
              onChange={(event) => setGoalType(event.target.value)}
            >
              {GOAL_TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pl-goal-priority">优先级（1 最高）</label>
            <select
              id="pl-goal-priority"
              className="select"
              value={priority}
              disabled={submitting}
              onChange={(event) => setPriority(event.target.value)}
            >
              {[1, 2, 3, 4, 5].map((value) => (
                <option key={value} value={String(value)}>
                  P{value}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pl-goal-date">目标日期</label>
            <input
              id="pl-goal-date"
              className="input"
              type="date"
              value={targetDate}
              disabled={submitting}
              onChange={(event) => setTargetDate(event.target.value)}
            />
            <span className="field__hint">可留空。</span>
          </div>
          <div className="field pl-form__wide">
            <label htmlFor="pl-goal-desc">描述</label>
            <textarea
              id="pl-goal-desc"
              className="textarea pl-textarea"
              placeholder="为什么定这个目标？达成标准是什么？"
              value={description}
              disabled={submitting}
              onChange={(event) => setDescription(event.target.value)}
            />
          </div>
          <div className="pl-form__actions">
            <button
              type="submit"
              className="btn btn--primary"
              disabled={submitting || !title.trim()}
            >
              {submitting ? '创建中…' : '创建目标'}
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">目标列表</h2>
          <div className="row">
            <span className="muted">共 {allGoals.length} 个</span>
            <select
              className="select pl-filter"
              value={statusFilter}
              aria-label="按状态筛选目标"
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              {STATUS_FILTERS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {goals.loading ? <LoadingBlock label="加载目标…" /> : null}
        {!goals.loading && goals.error ? (
          <ErrorState
            error={goals.error}
            title="目标列表加载失败"
            onRetry={goals.reload}
            hint="GET /planning/goals 需要 space 与用户身份。"
          />
        ) : null}

        {!goals.loading && !goals.error && allGoals.length === 0 ? (
          <EmptyState
            glyph="🎯"
            title="先建目标"
            description="还没有任何目标。用上面的表单建第一个：长期目标（半年以上）、阶段目标（1～3 个月）或短期目标（本周）。"
          />
        ) : null}

        {!goals.loading && !goals.error && allGoals.length > 0 && visibleGoals.length === 0 ? (
          <EmptyState
            compact
            glyph="🔍"
            title="该状态下没有目标"
            description="换个状态筛选，或把目标归档前先确认它真的结束了。"
            action={
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={() => setStatusFilter('')}
              >
                清空筛选
              </button>
            }
          />
        ) : null}

        {visibleGoals.length > 0 ? (
          <ul className="pl-goals">
            {visibleGoals.map((goal) => {
              const type = goalTypeMeta(goal.goal_type);
              const status = goalStatusMeta(goal.status);
              const priorityInfo = priorityMeta(goal.priority);
              const linkedPlans = plansByGoal.get(goal.id) ?? [];
              const expanded = expandedId === goal.id;
              return (
                <li key={goal.id} className="pl-goal">
                  <div className="pl-goal__head">
                    <div className="pl-goal__main">
                      <div className="row">
                        <span className={`badge badge--${type.tone}`}>{type.label}</span>
                        <span className="pl-goal__title">{goal.title}</span>
                        <span className={`badge badge--${status.tone} badge--sm`}>
                          {status.label}
                        </span>
                        <span className={`badge badge--${priorityInfo.tone} badge--sm`}>
                          {priorityInfo.label}
                        </span>
                      </div>
                      {goal.description ? (
                        <p className="pl-goal__desc">{goal.description}</p>
                      ) : null}
                      <p className="pl-goal__meta">
                        目标日期 {formatDate(goal.target_date)} · 创建于{' '}
                        {formatDate(goal.created_at)}
                        {linkedPlans.length > 0
                          ? ` · 关联计划 ${linkedPlans.length} 个`
                          : ''}
                      </p>
                    </div>

                    <div className="pl-goal__actions">
                      <button
                        type="button"
                        className="btn btn--ghost btn--sm"
                        aria-expanded={expanded}
                        onClick={() => setExpandedId(expanded ? null : goal.id)}
                      >
                        {expanded
                          ? '收起计划'
                          : linkedPlans.length > 0
                            ? `展开计划（${linkedPlans.length}）`
                            : '展开计划'}
                      </button>
                      {goal.status !== 'archived' ? (
                        confirmArchiveId === goal.id ? (
                          <>
                            <button
                              type="button"
                              className="btn btn--danger btn--sm"
                              disabled={archivingId === goal.id}
                              onClick={() => void handleArchive(goal)}
                            >
                              {archivingId === goal.id ? '归档中…' : '确认归档'}
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--sm"
                              onClick={() => setConfirmArchiveId(null)}
                            >
                              取消
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            className="btn btn--ghost btn--sm"
                            onClick={() => setConfirmArchiveId(goal.id)}
                          >
                            归档
                          </button>
                        )
                      ) : null}
                    </div>
                  </div>

                  {expanded ? (
                    <div className="pl-goal__plans">
                      {plans.loading ? (
                        <LoadingBlock label="加载关联计划…" />
                      ) : plans.error ? (
                        <p className="field__error">
                          关联计划加载失败：{plans.error.message}（{plans.error.code}）
                        </p>
                      ) : linkedPlans.length === 0 ? (
                        <p className="muted">
                          该目标还没有关联计划。
                          <Link to="/planning/plans">去新建计划</Link>
                        </p>
                      ) : (
                        <ul className="pl-plan-lite">
                          {linkedPlans.map((plan) => {
                            const planStatus = planStatusMeta(plan.status);
                            return (
                              <li key={plan.id}>
                                <span className={`badge badge--${planStatus.tone} badge--sm`}>
                                  {planStatus.label}
                                </span>
                                <span className="pl-plan-lite__title">{plan.title}</span>
                                <span className="muted">
                                  {formatDateRange(plan.start_date, plan.end_date)}
                                </span>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
      </section>
    </div>
  );
}