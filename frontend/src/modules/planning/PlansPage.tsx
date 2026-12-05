import { useMemo, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { archivePlan, createPlan, listGoals, listPlans, updatePlan } from './api';
import {
  describeError,
  formatDate,
  formatDateRange,
  goalStatusMeta,
  goalTypeMeta,
  planStatusMeta,
} from './format';
import type { Goal, Plan } from './types';
import './planning.css';

/** ``/planning/plans``：计划列表、新建、关联目标（含对已有计划改关联）。 */
export default function PlansPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const toast = useToast();

  const plans = useAsyncData(listPlans, [currentSpaceId]);
  const goals = useAsyncData(listGoals, [currentSpaceId]);

  const [title, setTitle] = useState('');
  const [goalId, setGoalId] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [confirmArchiveId, setConfirmArchiveId] = useState<string | null>(null);
  const [archivingId, setArchivingId] = useState<string | null>(null);
  const [linkingId, setLinkingId] = useState<string | null>(null);

  const goalMap = useMemo(() => {
    const map = new Map<string, Goal>();
    for (const goal of goals.data ?? []) map.set(goal.id, goal);
    return map;
  }, [goals.data]);

  const planList = plans.data ?? [];
  const selectableGoals = (goals.data ?? []).filter((goal) => goal.status !== 'archived');
  const activeCount = planList.filter((plan) => plan.status === 'active').length;

  const handleCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      toast.error('计划标题不能为空');
      return;
    }
    if (startDate && endDate && startDate > endDate) {
      toast.error('开始日期不能晚于结束日期');
      return;
    }
    setSubmitting(true);
    try {
      await createPlan({
        title: cleanTitle,
        goal_id: goalId || null,
        start_date: startDate || null,
        end_date: endDate || null,
      });
      toast.success(`计划「${cleanTitle}」已创建`);
      setTitle('');
      setGoalId('');
      setStartDate('');
      setEndDate('');
      plans.reload();
    } catch (error) {
      toast.error(describeError(error, '创建计划失败'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleLinkGoal = async (plan: Plan, nextGoalId: string): Promise<void> => {
    setLinkingId(plan.id);
    try {
      await updatePlan(plan.id, { goal_id: nextGoalId || null });
      toast.success(
        nextGoalId ? '已更新计划关联的目标' : `已解除「${plan.title}」的目标关联`,
      );
      plans.reload();
    } catch (error) {
      toast.error(describeError(error, '更新关联目标失败'));
    } finally {
      setLinkingId(null);
    }
  };

  const handleArchive = async (plan: Plan): Promise<void> => {
    setArchivingId(plan.id);
    try {
      await archivePlan(plan.id);
      toast.success(`已归档「${plan.title}」`);
      setConfirmArchiveId(null);
      plans.reload();
    } catch (error) {
      toast.error(describeError(error, '归档计划失败'));
    } finally {
      setArchivingId(null);
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">计划</h1>
          <p className="page__subtitle">
            计划挂在目标之下，给出起止时间；任务再挂在计划上。归档是软删除
            （status=archived），历史数据保留。
          </p>
        </div>
        <div className="row">
          <Link to="/planning/goals" className="btn btn--ghost">
            目标
          </Link>
          <Link to="/planning/tasks" className="btn btn--primary">
            任务
          </Link>
        </div>
      </header>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">新建计划</h2>
          <span className="muted">POST /planning/plans</span>
        </div>
        <form className="pl-form" onSubmit={(event) => void handleCreate(event)}>
          <div className="field pl-form__wide">
            <label htmlFor="pl-plan-title">标题</label>
            <input
              id="pl-plan-title"
              className="input"
              placeholder="例如：六级听力专项 8 周"
              value={title}
              maxLength={300}
              disabled={submitting}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="pl-plan-goal">关联目标</label>
            <select
              id="pl-plan-goal"
              className="select"
              value={goalId}
              disabled={submitting}
              onChange={(event) => setGoalId(event.target.value)}
            >
              <option value="">不关联（可稍后补）</option>
              {selectableGoals.map((goal) => (
                <option key={goal.id} value={goal.id}>
                  {goal.title}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pl-plan-start">开始日期</label>
            <input
              id="pl-plan-start"
              className="input"
              type="date"
              value={startDate}
              disabled={submitting}
              onChange={(event) => setStartDate(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="pl-plan-end">结束日期</label>
            <input
              id="pl-plan-end"
              className="input"
              type="date"
              value={endDate}
              disabled={submitting}
              onChange={(event) => setEndDate(event.target.value)}
            />
          </div>
          <div className="pl-form__actions">
            <button
              type="submit"
              className="btn btn--primary"
              disabled={submitting || !title.trim()}
            >
              {submitting ? '创建中…' : '创建计划'}
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">计划列表</h2>
          <span className="muted">
            共 {planList.length} 个 · 进行中 {activeCount} 个
          </span>
        </div>

        {plans.loading ? <LoadingBlock label="加载计划…" /> : null}
        {!plans.loading && plans.error ? (
          <ErrorState
            error={plans.error}
            title="计划列表加载失败"
            onRetry={plans.reload}
            hint="GET /planning/plans 需要 space 与用户身份。"
          />
        ) : null}

        {!plans.loading && !plans.error && planList.length === 0 ? (
          <EmptyState
            glyph="🗂️"
            title={selectableGoals.length === 0 ? '先建目标，再建计划' : '还没有计划'}
            description={
              selectableGoals.length === 0
                ? '计划需要挂在目标之下才有意义。先去目标页建一个目标，再回来拆计划。'
                : '用上面的表单建第一个计划：给它一个目标、一段起止时间。'
            }
            action={
              selectableGoals.length === 0 ? (
                <Link to="/planning/goals" className="btn btn--primary btn--sm">
                  去建目标
                </Link>
              ) : null
            }
          />
        ) : null}

        {planList.length > 0 ? (
          <ul className="pl-plans">
            {planList.map((plan) => {
              const status = planStatusMeta(plan.status);
              const goal = plan.goal_id ? goalMap.get(plan.goal_id) : undefined;
              const goalStatus = goal ? goalStatusMeta(goal.status) : null;
              const goalType = goal ? goalTypeMeta(goal.goal_type) : null;
              return (
                <li key={plan.id} className="pl-plan">
                  <div className="pl-plan__main">
                    <div className="row">
                      <span className={`badge badge--${status.tone}`}>{status.label}</span>
                      <span className="pl-plan__title">{plan.title}</span>
                      {goal && goalType ? (
                        <span className={`badge badge--${goalType.tone} badge--sm`}>
                          {goalType.label}
                        </span>
                      ) : null}
                      {goal && goalStatus ? (
                        <span className={`badge badge--${goalStatus.tone} badge--sm`}>
                          目标 · {goalStatus.label}
                        </span>
                      ) : (
                        <span className="badge badge--outline badge--sm">未关联目标</span>
                      )}
                    </div>
                    <p className="pl-plan__meta">
                      目标：{goal ? goal.title : '—'} · {formatDateRange(plan.start_date, plan.end_date)}{' '}
                      · 创建于 {formatDate(plan.created_at)}
                    </p>
                  </div>

                  <div className="pl-plan__actions">
                    <select
                      className="select pl-link"
                      value={plan.goal_id ?? ''}
                      aria-label={`为「${plan.title}」切换关联目标`}
                      disabled={linkingId === plan.id}
                      onChange={(event) => void handleLinkGoal(plan, event.target.value)}
                    >
                      <option value="">不关联目标</option>
                      {selectableGoals.map((option) => (
                        <option key={option.id} value={option.id}>
                          {option.title}
                        </option>
                      ))}
                    </select>
                    {confirmArchiveId === plan.id ? (
                      <>
                        <button
                          type="button"
                          className="btn btn--danger btn--sm"
                          disabled={archivingId === plan.id}
                          onClick={() => void handleArchive(plan)}
                        >
                          {archivingId === plan.id ? '归档中…' : '确认归档'}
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
                        onClick={() => setConfirmArchiveId(plan.id)}
                      >
                        归档
                      </button>
                    )}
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