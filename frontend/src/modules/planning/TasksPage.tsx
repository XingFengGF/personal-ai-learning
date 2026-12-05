import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { completeTask, createTask, listGoals, listPlans, listTasks, updateTask } from './api';
import {
  describeError,
  formatDateTime,
  fromDateTimeLocal,
  isTaskOpen,
  postponeReasonLabel,
  readPostponeInfo,
  TASK_STATUS_OPTIONS,
  TASK_TYPE_OPTIONS,
  taskStatusMeta,
  taskTypeMeta,
} from './format';
import { TaskCompleteDialog } from './TaskCompleteDialog';
import { TaskEditDialog } from './TaskEditDialog';
import type { Task, TaskPatchPayload } from './types';
import './planning.css';

/** ``/planning/tasks``：筛选（status / due_before）、新建、编辑、完成（弹窗填耗时秒）。 */
export default function TasksPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const toast = useToast();

  // 筛选：草稿态（输入中）与已应用态分开，避免每个按键都打一次后端。
  const [statusDraft, setStatusDraft] = useState('');
  const [dueBeforeDraft, setDueBeforeDraft] = useState('');
  const [appliedStatus, setAppliedStatus] = useState('');
  const [appliedDueBefore, setAppliedDueBefore] = useState<string | null>(null);

  const tasks = useAsyncData(
    () => listTasks({ status: appliedStatus || null, due_before: appliedDueBefore }),
    [currentSpaceId, appliedStatus, appliedDueBefore],
  );
  const goals = useAsyncData(listGoals, [currentSpaceId]);
  const plans = useAsyncData(listPlans, [currentSpaceId]);

  const [title, setTitle] = useState('');
  const [taskType, setTaskType] = useState('review');
  const [dueAt, setDueAt] = useState('');
  const [goalId, setGoalId] = useState('');
  const [planId, setPlanId] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const [editTarget, setEditTarget] = useState<Task | null>(null);
  const [editSubmitting, setEditSubmitting] = useState(false);
  const [completeTarget, setCompleteTarget] = useState<Task | null>(null);
  const [completing, setCompleting] = useState(false);

  const taskList = tasks.data ?? [];
  const filtered = appliedStatus !== '' || appliedDueBefore !== null;

  const handleApplyFilters = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const dueBefore = dueBeforeDraft.trim() ? fromDateTimeLocal(dueBeforeDraft) : null;
    if (dueBeforeDraft.trim() && dueBefore === null) {
      toast.error('截止筛选时间格式不正确');
      return;
    }
    setAppliedStatus(statusDraft);
    setAppliedDueBefore(dueBefore);
  };

  const handleResetFilters = (): void => {
    setStatusDraft('');
    setDueBeforeDraft('');
    setAppliedStatus('');
    setAppliedDueBefore(null);
  };

  const handleCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      toast.error('任务标题不能为空');
      return;
    }
    if (dueAt.trim() && fromDateTimeLocal(dueAt) === null) {
      toast.error('截止时间格式不正确');
      return;
    }
    setSubmitting(true);
    try {
      await createTask({
        title: cleanTitle,
        task_type: taskType,
        due_at: fromDateTimeLocal(dueAt),
        goal_id: goalId || null,
        plan_id: planId || null,
        payload: {},
      });
      toast.success(`任务「${cleanTitle}」已创建`);
      setTitle('');
      setDueAt('');
      setGoalId('');
      setPlanId('');
      tasks.reload();
    } catch (error) {
      // 422：例如 title 为空、task_type 不在枚举内 —— toast 会带后端 code。
      toast.error(describeError(error, '创建任务失败'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleEdit = async (patch: TaskPatchPayload): Promise<void> => {
    const target = editTarget;
    if (!target) return;
    setEditSubmitting(true);
    try {
      await updateTask(target.task_id, patch);
      toast.success('任务已更新');
      setEditTarget(null);
      tasks.reload();
    } catch (error) {
      toast.error(describeError(error, '更新任务失败'));
    } finally {
      setEditSubmitting(false);
    }
  };

  const handleComplete = async (durationSec: number | null): Promise<void> => {
    const target = completeTarget;
    if (!target) return;
    setCompleting(true);
    try {
      await completeTask(target, durationSec);
      toast.success(
        durationSec === null
          ? '任务已完成（未记录耗时）'
          : `任务已完成，记录耗时 ${durationSec} 秒`,
      );
      setCompleteTarget(null);
      tasks.reload();
    } catch (error) {
      toast.error(describeError(error, '完成任务失败'));
    } finally {
      setCompleting(false);
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">任务</h1>
          <p className="page__subtitle">
            任务的状态机由后端决定（pending / in_progress / done / postponed /
            cancelled）；完成时可填耗时秒，用于当天容量账本。
          </p>
        </div>
        <div className="row">
          <Link to="/planning" className="btn btn--ghost">
            返回概览
          </Link>
          <Link to="/planning/plans" className="btn btn--ghost">
            计划
          </Link>
        </div>
      </header>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">筛选</h2>
          <span className="muted">
            GET /planning/tasks?status=&amp;due_before=
            {filtered ? ' · 已应用' : ''}
          </span>
        </div>
        <form className="pl-form" onSubmit={handleApplyFilters}>
          <div className="field">
            <label htmlFor="pl-task-status">状态</label>
            <select
              id="pl-task-status"
              className="select"
              value={statusDraft}
              onChange={(event) => setStatusDraft(event.target.value)}
            >
              <option value="">全部状态</option>
              {TASK_STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pl-task-due-before">截止不晚于</label>
            <input
              id="pl-task-due-before"
              className="input"
              type="datetime-local"
              value={dueBeforeDraft}
              onChange={(event) => setDueBeforeDraft(event.target.value)}
            />
            <span className="field__hint">按本地时区输入，提交时转成 UTC ISO。</span>
          </div>
          <div className="pl-form__actions">
            <button type="submit" className="btn btn--primary" disabled={tasks.loading}>
              应用筛选
            </button>
            <button type="button" className="btn btn--ghost" onClick={handleResetFilters}>
              重置
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">新建任务</h2>
          <span className="muted">POST /planning/tasks</span>
        </div>
        <form className="pl-form" onSubmit={(event) => void handleCreate(event)}>
          <div className="field pl-form__wide">
            <label htmlFor="pl-task-title">标题</label>
            <input
              id="pl-task-title"
              className="input"
              placeholder="例如：复习第 3 章错题"
              value={title}
              maxLength={300}
              disabled={submitting}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="pl-task-type">类型</label>
            <select
              id="pl-task-type"
              className="select"
              value={taskType}
              disabled={submitting}
              onChange={(event) => setTaskType(event.target.value)}
            >
              {TASK_TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pl-task-due">截止时间</label>
            <input
              id="pl-task-due"
              className="input"
              type="datetime-local"
              value={dueAt}
              disabled={submitting}
              onChange={(event) => setDueAt(event.target.value)}
            />
            <span className="field__hint">可留空（不限时）。</span>
          </div>
          <div className="field">
            <label htmlFor="pl-task-goal">关联目标</label>
            <select
              id="pl-task-goal"
              className="select"
              value={goalId}
              disabled={submitting}
              onChange={(event) => setGoalId(event.target.value)}
            >
              <option value="">不关联</option>
              {(goals.data ?? [])
                .filter((goal) => goal.status !== 'archived')
                .map((goal) => (
                  <option key={goal.id} value={goal.id}>
                    {goal.title}
                  </option>
                ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pl-task-plan">关联计划</label>
            <select
              id="pl-task-plan"
              className="select"
              value={planId}
              disabled={submitting}
              onChange={(event) => setPlanId(event.target.value)}
            >
              <option value="">不关联</option>
              {(plans.data ?? [])
                .filter((plan) => plan.status !== 'archived')
                .map((plan) => (
                  <option key={plan.id} value={plan.id}>
                    {plan.title}
                  </option>
                ))}
            </select>
          </div>
          <div className="pl-form__actions">
            <button
              type="submit"
              className="btn btn--primary"
              disabled={submitting || !title.trim()}
            >
              {submitting ? '创建中…' : '创建任务'}
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">任务列表</h2>
          <span className="muted">
            共 {taskList.length} 条
            {appliedStatus ? ` · 状态 ${taskStatusMeta(appliedStatus).label}` : ''}
            {appliedDueBefore ? ` · 截止 ≤ ${formatDateTime(appliedDueBefore)}` : ''}
          </span>
        </div>

        {tasks.loading ? <LoadingBlock label="加载任务…" /> : null}
        {!tasks.loading && tasks.error ? (
          <ErrorState
            error={tasks.error}
            title="任务列表加载失败"
            onRetry={tasks.reload}
            hint="GET /planning/tasks 需要 space 与用户身份；status 或 due_before 不合法时后端返回 422。"
          />
        ) : null}

        {!tasks.loading && !tasks.error && taskList.length === 0 ? (
          <EmptyState
            glyph="🗒️"
            title={filtered ? '没有符合条件的任务' : '还没有任务'}
            description={
              filtered
                ? '换个状态或时间范围再试。'
                : '用上面的表单建第一条任务，或让调度器按计划生成。'
            }
            action={
              filtered ? (
                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  onClick={handleResetFilters}
                >
                  清空筛选
                </button>
              ) : null
            }
          />
        ) : null}

        {taskList.length > 0 ? (
          <ul className="pl-task-list pl-task-list--flush">
            {taskList.map((task) => {
              const type = taskTypeMeta(task.task_type);
              const status = taskStatusMeta(task.status);
              const postpone = readPostponeInfo(task.payload);
              return (
                <li key={task.task_id} className="pl-task">
                  <div className="pl-task__main">
                    <div className="row">
                      <span className={`badge badge--${type.tone}`}>{type.label}</span>
                      <span className="pl-task__title">{task.title}</span>
                      <span className={`badge badge--${status.tone} badge--sm`}>
                        {status.label}
                      </span>
                    </div>
                    <p className="pl-task__meta">
                      截止 {formatDateTime(task.due_at)}
                      {postpone.count > 0
                        ? ` · 已顺延 ${postpone.count} 次${
                            postpone.reason
                              ? `（${postponeReasonLabel(postpone.reason)}）`
                              : ''
                          }`
                        : ''}
                    </p>
                  </div>
                  <div className="pl-task__actions">
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      onClick={() => setEditTarget(task)}
                    >
                      编辑
                    </button>
                    {isTaskOpen(task) ? (
                      <button
                        type="button"
                        className="btn btn--primary btn--sm"
                        onClick={() => setCompleteTarget(task)}
                      >
                        完成
                      </button>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}
      </section>

      {editTarget ? (
        <TaskEditDialog
          task={editTarget}
          submitting={editSubmitting}
          onCancel={() => {
            if (!editSubmitting) setEditTarget(null);
          }}
          onConfirm={(patch) => void handleEdit(patch)}
        />
      ) : null}

      {completeTarget ? (
        <TaskCompleteDialog
          task={completeTarget}
          submitting={completing}
          onCancel={() => {
            if (!completing) setCompleteTarget(null);
          }}
          onConfirm={(durationSec) => void handleComplete(durationSec)}
        />
      ) : null}
    </div>
  );
}