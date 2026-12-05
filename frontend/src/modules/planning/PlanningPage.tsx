import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import {
  allocateCapacity,
  completeTask,
  createExam,
  createTask,
  deleteExam,
  getCapacityToday,
  listExams,
  listGoals,
  listTodayTasks,
  postponeTask,
} from './api';
import {
  clampRatio,
  countdownLabel,
  countdownTone,
  daysUntil,
  describeError,
  formatDateTime,
  formatExamWhen,
  fromDateTimeLocal,
  isEndpointMissing,
  isTaskOpen,
  parseExams,
  percentOf,
  postponeReasonLabel,
  POSTPONE_REASONS,
  readPostponeInfo,
  taskStatusMeta,
  taskTypeMeta,
  TASK_TYPE_OPTIONS,
  todayDateInput,
  todayEndLocal,
} from './format';
import { TaskCompleteDialog } from './TaskCompleteDialog';
import type { Capacity, CapacityAllocateResult, Task } from './types';
import './planning.css';

/**
 * ``/planning`` 概览：今日任务（完成 / 顺延 / 原因）、今日容量卡、
 * 考试倒计时（有数据时；``/planning/exams`` 404 则隐藏并提示）。
 */
export default function PlanningPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const toast = useToast();

  const today = useAsyncData(listTodayTasks, [currentSpaceId]);
  const capacity = useAsyncData(getCapacityToday, [currentSpaceId]);
  const goals = useAsyncData(listGoals, [currentSpaceId]);
  const exams = useAsyncData(listExams, [currentSpaceId]);

  const [completeTarget, setCompleteTarget] = useState<Task | null>(null);
  const [completing, setCompleting] = useState(false);
  const [postponingId, setPostponingId] = useState<string | null>(null);
  const [allocating, setAllocating] = useState(false);
  const [allocation, setAllocation] = useState<CapacityAllocateResult | null>(null);
  // 概览页内联「新建任务」：默认截止今天 23:59，保证建完就能出现在今日列表里。
  const [taskTitle, setTaskTitle] = useState('');
  const [taskType, setTaskType] = useState('review');
  const [taskDue, setTaskDue] = useState(todayEndLocal());
  const [creatingTask, setCreatingTask] = useState(false);
  const [examSubject, setExamSubject] = useState('');
  const [examDate, setExamDate] = useState(todayDateInput());
  const [savingExam, setSavingExam] = useState(false);
  const [deletingExamId, setDeletingExamId] = useState<string | null>(null);

  const todayTasks = today.data ?? [];
  const doneCount = todayTasks.filter((task) => task.status === 'done').length;
  const openCount = todayTasks.filter(isTaskOpen).length;
  const postponedCount = todayTasks.filter((task) => task.status === 'postponed').length;
  const deferredCount = allocation?.deferred.length ?? 0;

  const examsMissing = exams.error !== null && isEndpointMissing(exams.error);
  const examItems = parseExams(exams.data);
  const showGoalGuide = !goals.loading && goals.error === null && (goals.data?.length ?? 0) === 0;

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
      today.reload();
      capacity.reload();
    } catch (error) {
      toast.error(describeError(error, '完成任务失败'));
    } finally {
      setCompleting(false);
    }
  };

  const handlePostpone = async (task: Task, reason: string): Promise<void> => {
    setPostponingId(task.task_id);
    try {
      const result = await postponeTask(task.task_id, reason);
      toast.success(
        `已顺延到 ${formatDateTime(result.target_due_at)}（第 ${result.postponed_count} 次）`,
      );
      if (result.load_renegotiation_required) {
        toast.info('该任务已连续顺延 3 次以上，建议重新协商负荷。');
      }
      today.reload();
      capacity.reload();
    } catch (error) {
      // 409：任务已完成 / 已取消 / 未到期 —— 后端 code 会出现在提示里。
      toast.error(describeError(error, '顺延任务失败'));
    } finally {
      setPostponingId(null);
    }
  };

  const handleAllocate = async (): Promise<void> => {
    setAllocating(true);
    try {
      const result = await allocateCapacity();
      setAllocation(result);
      toast.success(
        `分配完成：入选 ${result.allocated.length} 项，顺延 ${result.deferred.length} 项`,
      );
      capacity.reload();
      today.reload();
    } catch (error) {
      toast.error(describeError(error, '容量分配失败'));
    } finally {
      setAllocating(false);
    }
  };

  const handleCreateTask = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const cleanTitle = taskTitle.trim();
    if (!cleanTitle) {
      toast.error('请填写任务标题');
      return;
    }
    if (taskDue.trim() && fromDateTimeLocal(taskDue) === null) {
      toast.error('截止时间格式不正确');
      return;
    }
    setCreatingTask(true);
    try {
      await createTask({
        title: cleanTitle,
        task_type: taskType,
        due_at: fromDateTimeLocal(taskDue),
        payload: {},
      });
      toast.success(`任务「${cleanTitle}」已加入今日`);
      setTaskTitle('');
      today.reload();
      capacity.reload();
    } catch (error) {
      // 422：title 为空 / task_type 不在枚举内 —— toast 里能看到后端 code。
      toast.error(describeError(error, '新建任务失败'));
    } finally {
      setCreatingTask(false);
    }
  };

  const handleCreateExam = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const subject = examSubject.trim();
    if (!subject) {
      toast.error('请填写考试科目');
      return;
    }
    if (!examDate) {
      toast.error('请选择考试日期');
      return;
    }
    setSavingExam(true);
    try {
      await createExam({ subject, exam_date: examDate });
      toast.success('考试已加入倒计时');
      setExamSubject('');
      exams.reload();
    } catch (error) {
      // 后端未部署 exams 时是 404；422 时是字段校验 —— toast 都会带 code。
      toast.error(describeError(error, '添加考试失败'));
    } finally {
      setSavingExam(false);
    }
  };

  const handleDeleteExam = async (examId: string): Promise<void> => {
    setDeletingExamId(examId);
    try {
      await deleteExam(examId);
      toast.success('考试已删除');
      exams.reload();
    } catch (error) {
      toast.error(describeError(error, '删除考试失败'));
    } finally {
      setDeletingExamId(null);
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">目标与计划</h1>
          <p className="page__subtitle">
            今天做什么、还剩多少容量、离考试还有几天 —— 数据都来自后端
            <code> /api/v1/planning</code>，顺延与配额规则由服务端决定。
          </p>
        </div>
        <div className="row">
          <Link to="/planning/goals" className="btn btn--ghost">
            目标
          </Link>
          <Link to="/planning/plans" className="btn btn--ghost">
            计划
          </Link>
          <Link to="/planning/tasks" className="btn btn--primary">
            任务
          </Link>
        </div>
      </header>

      {showGoalGuide ? (
        <section className="card pl-guide">
          <EmptyState
            glyph="🎯"
            title="先建目标"
            description="目标是一切的锚点：先定一个目标，再挂计划，最后拆成今天能完成的任务。没有目标时，任务与计划会失去上下文。"
            action={
              <Link to="/planning/goals" className="btn btn--primary btn--sm">
                去建第一个目标
              </Link>
            }
          />
        </section>
      ) : null}

      <div className="grid-2">
        <section className="card">
          <div className="card__header">
            <h2 className="card__title">今日任务</h2>
            <span className="muted">
              {todayTasks.length > 0
                ? `共 ${todayTasks.length} 项 · ${doneCount} 已完成 · ${openCount} 待办`
                : '今天'}
            </span>
          </div>

          <form
            className="pl-form pl-quick-task"
            onSubmit={(event) => void handleCreateTask(event)}
          >
            <div className="field pl-form__wide">
              <label htmlFor="pl-quick-title">新建任务</label>
              <input
                id="pl-quick-title"
                className="input"
                placeholder="例如：复习第 3 章错题"
                value={taskTitle}
                maxLength={300}
                disabled={creatingTask}
                onChange={(event) => setTaskTitle(event.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="pl-quick-type">类型</label>
              <select
                id="pl-quick-type"
                className="select"
                value={taskType}
                disabled={creatingTask}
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
              <label htmlFor="pl-quick-due">截止时间</label>
              <input
                id="pl-quick-due"
                className="input"
                type="datetime-local"
                value={taskDue}
                disabled={creatingTask}
                onChange={(event) => setTaskDue(event.target.value)}
              />
              <span className="field__hint">默认今天 23:59，清空表示不限时。</span>
            </div>
            <div className="pl-form__actions">
              <button
                type="submit"
                className="btn btn--primary btn--sm"
                disabled={creatingTask || !taskTitle.trim()}
              >
                {creatingTask ? '创建中…' : '加入今日'}
              </button>
              <span className="muted pl-quick-task__hint">POST /planning/tasks</span>
            </div>
          </form>

          {today.loading ? <LoadingBlock label="加载今日任务…" /> : null}
          {!today.loading && today.error ? (
            <ErrorState
              error={today.error}
              title="今日任务加载失败"
              onRetry={today.reload}
              hint="GET /planning/tasks/today 需要 space 与用户身份。"
            />
          ) : null}
          {!today.loading && !today.error && todayTasks.length === 0 ? (
            <EmptyState
              glyph="🗓️"
              title="今天没有安排任务"
              description="用上面的「新建任务」加一条，或点右侧「重新分配」让调度器按容量排一批。"
              action={
                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={() => document.getElementById('pl-quick-title')?.focus()}
                >
                  就在上面建一条
                </button>
              }
            />
          ) : null}

          {todayTasks.length > 0 ? (
            <ul className="pl-task-list">
              {todayTasks.map((task) => (
                <TodayTaskRow
                  key={task.task_id}
                  task={task}
                  busy={postponingId === task.task_id}
                  onComplete={() => setCompleteTarget(task)}
                  onPostpone={(reason) => void handlePostpone(task, reason)}
                />
              ))}
            </ul>
          ) : null}
        </section>

        <section className="card">
          <div className="card__header">
            <h2 className="card__title">今日容量</h2>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={allocating}
              onClick={() => void handleAllocate()}
            >
              {allocating ? '分配中…' : '重新分配'}
            </button>
          </div>

          {capacity.loading ? <LoadingBlock label="读取容量账本…" /> : null}
          {!capacity.loading && capacity.error ? (
            <ErrorState
              error={capacity.error}
              title="今日容量加载失败"
              onRetry={capacity.reload}
              hint="GET /planning/capacity/today 需要用户身份；调度内核未就绪时返回 scheduler_unavailable。"
            />
          ) : null}
          {capacity.data ? (
            <CapacityPanel capacity={capacity.data} postponedCount={postponedCount + deferredCount} />
          ) : null}

          <p className="pl-capacity__note muted">
            顺延项 = 今日状态为 postponed 的任务 {postponedCount} 项
            {allocation
              ? ` + 本次分配 deferred ${deferredCount} 项（共 ${allocation.allocated.length} 项入选，配额 ${allocation.quota}）`
              : '；点「重新分配」会调用 POST /planning/capacity/allocate，可看到本轮的 deferred 数量。'}
          </p>
        </section>
      </div>

      {exams.loading ? (
        <section className="card">
          <LoadingBlock label="读取考试倒计时…" />
        </section>
      ) : null}

      {!exams.loading && examsMissing ? (
        <p className="notice notice--warn pl-exam-missing">
          考试倒计时卡片已隐藏：当前后端没有 <code>GET /planning/exams</code>（HTTP{' '}
          {exams.error?.status ?? 404}）。其余功能不受影响。
        </p>
      ) : null}

      {!exams.loading && !examsMissing && exams.error ? (
        <ErrorState
          error={exams.error}
          title="考试倒计时加载失败"
          onRetry={exams.reload}
          hint="GET /planning/exams 返回 ExamOut（subject / exam_date / note）；后端未挂载该路由时卡片会自动隐藏。"
        />
      ) : null}

      {!exams.loading && !exams.error ? (
        <section className="card">
          <div className="card__header">
            <h2 className="card__title">考试倒计时</h2>
            <span className="muted">GET / POST / DELETE /planning/exams</span>
          </div>

          {examItems.length === 0 ? (
            <EmptyState
              compact
              glyph="📝"
              title="还没有考试安排"
              description="添加考试后，这里按剩余天数排序显示倒计时。"
            />
          ) : (
            <ul className="pl-exams">
              {examItems.slice(0, 6).map((exam) => {
                const days = daysUntil(exam.exam_at);
                return (
                  <li key={exam.id} className="pl-exam">
                    <div className="pl-exam__main">
                      <span className="pl-exam__title">{exam.title}</span>
                      <span className="pl-exam__meta">
                        {formatExamWhen(exam)}
                        {exam.note ? ` · ${exam.note}` : ''}
                      </span>
                    </div>
                    <span className={`badge badge--${countdownTone(days)}`}>
                      {countdownLabel(days)}
                    </span>
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      disabled={deletingExamId === exam.id}
                      onClick={() => void handleDeleteExam(exam.id)}
                    >
                      {deletingExamId === exam.id ? '删除中…' : '删除'}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}

          <form className="pl-exam-form" onSubmit={(event) => void handleCreateExam(event)}>
            <div className="field">
              <label htmlFor="pl-exam-subject">添加考试</label>
              <input
                id="pl-exam-subject"
                className="input"
                placeholder="例如：数学"
                value={examSubject}
                maxLength={64}
                disabled={savingExam}
                onChange={(event) => setExamSubject(event.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="pl-exam-date">考试日期</label>
              <input
                id="pl-exam-date"
                className="input"
                type="date"
                value={examDate}
                disabled={savingExam}
                onChange={(event) => setExamDate(event.target.value)}
              />
            </div>
            <button
              type="submit"
              className="btn btn--ghost"
              disabled={savingExam || !examSubject.trim() || !examDate}
            >
              {savingExam ? '保存中…' : '加入倒计时'}
            </button>
          </form>
          <p className="muted pl-capacity__note">
            对应后端 <code>POST /planning/exams</code>（body：subject / exam_date / note）；
            后端未挂载该路由时卡片自动隐藏，失败时 toast 会显示后端 code。
          </p>
        </section>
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

function CapacityPanel({
  capacity,
  postponedCount,
}: {
  capacity: Capacity;
  postponedCount: number;
}): ReactElement {
  const ratio = clampRatio(capacity.total, capacity.quota);
  return (
    <div className="pl-capacity">
      <div className="pl-capacity__head">
        <span className="pl-capacity__big">
          {capacity.total} <span className="pl-capacity__sep">/</span> {capacity.quota}
        </span>
        <span className="muted">已分配 / 上限 · {percentOf(capacity.total, capacity.quota)}</span>
      </div>
      <div
        className="pl-bar"
        role="progressbar"
        aria-label="今日容量占用"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(ratio * 100)}
      >
        <span className="pl-bar__fill" style={{ width: `${ratio * 100}%` }} />
      </div>
      <dl className="pl-facts">
        <div>
          <dt>新学</dt>
          <dd>{capacity.allocated_new}</dd>
        </div>
        <div>
          <dt>复习</dt>
          <dd>{capacity.allocated_review}</dd>
        </div>
        <div>
          <dt>其他</dt>
          <dd>{capacity.allocated_other}</dd>
        </div>
        <div>
          <dt>剩余</dt>
          <dd>{capacity.remaining}</dd>
        </div>
        <div>
          <dt>已用</dt>
          <dd>{capacity.used_minutes} 分钟</dd>
        </div>
        <div>
          <dt>顺延项</dt>
          <dd>{postponedCount}</dd>
        </div>
        <div>
          <dt>账本日</dt>
          <dd>{capacity.day}</dd>
        </div>
      </dl>
    </div>
  );
}

interface TodayTaskRowProps {
  task: Task;
  busy: boolean;
  onComplete: () => void;
  onPostpone: (reason: string) => void;
}

function TodayTaskRow({
  task,
  busy,
  onComplete,
  onPostpone,
}: TodayTaskRowProps): ReactElement {
  const [reason, setReason] = useState('user');
  const type = taskTypeMeta(task.task_type);
  const status = taskStatusMeta(task.status);
  const postpone = readPostponeInfo(task.payload);
  const open = isTaskOpen(task);

  return (
    <li className="pl-task">
      <div className="pl-task__main">
        <div className="row">
          <span className={`badge badge--${type.tone}`}>{type.label}</span>
          <span className="pl-task__title">{task.title}</span>
          <span className={`badge badge--${status.tone} badge--sm`}>{status.label}</span>
        </div>
        <p className="pl-task__meta">
          截止 {formatDateTime(task.due_at)}
          {postpone.count > 0
            ? ` · 已顺延 ${postpone.count} 次${
                postpone.reason ? `（${postponeReasonLabel(postpone.reason)}）` : ''
              }`
            : ''}
        </p>
      </div>

      {open ? (
        <div className="pl-task__actions">
          <button type="button" className="btn btn--primary btn--sm" onClick={onComplete}>
            完成
          </button>
          <select
            className="select pl-reason"
            value={reason}
            aria-label={`顺延原因：${task.title}`}
            disabled={busy}
            onChange={(event) => setReason(event.target.value)}
          >
            {POSTPONE_REASONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            disabled={busy}
            onClick={() => onPostpone(reason)}
          >
            {busy ? '处理中…' : '顺延'}
          </button>
        </div>
      ) : null}
    </li>
  );
}