/**
 * planning 模块的数据层。
 *
 * 约定：
 * - 只依赖 ``kernel/api/client``（统一鉴权、retry、错误信封），不 import 其他业务模块；
 * - 路径相对 ``VITE_API_BASE_URL``（默认 ``/api/v1``）；后端 planning 路由挂在
 *   ``/api/v1/planning``，所以这里统一以 ``MODULE_PATH`` 开头；
 * - ``client`` 只暴露 ``api.get/api.post``，PATCH / DELETE 用底层 ``request``；
 * - 后端 Pydantic 模型是 ``extra="forbid"``：调用方只能传 schema 声明过的键，
 *   ``JSON.stringify`` 会丢掉 ``undefined``，因此「不传某个字段」= 不改它。
 */
import { api, request } from '../../kernel/api/client';
import type {
  Capacity,
  CapacityAllocateResult,
  ExamCreatePayload,
  ExamRecord,
  Goal,
  GoalCreatePayload,
  GoalPatchPayload,
  Plan,
  PlanCreatePayload,
  PlanPatchPayload,
  Task,
  TaskCreatePayload,
  TaskPatchPayload,
  TaskPostponeResult,
} from './types';

/** 后端路由前缀（``app/modules/planning/api.py`` 挂载在 ``/api/v1/planning``）。 */
export const MODULE_PATH = '/planning';

function idPath(id: string): string {
  return encodeURIComponent(id);
}

// ---------------------------------------------------------------------- 目标
/** ``GET /planning/goals?status=`` */
export function listGoals(status?: string | null): Promise<Goal[]> {
  return api.get<Goal[]>(`${MODULE_PATH}/goals`, { query: { status } });
}

/** ``POST /planning/goals`` → 201 */
export function createGoal(payload: GoalCreatePayload): Promise<Goal> {
  return api.post<Goal>(`${MODULE_PATH}/goals`, payload);
}

/** ``PATCH /planning/goals/{id}`` */
export function updateGoal(goalId: string, payload: GoalPatchPayload): Promise<Goal> {
  return request<Goal>(`${MODULE_PATH}/goals/${idPath(goalId)}`, {
    method: 'PATCH',
    json: payload,
  });
}

/** ``POST /planning/goals/{id}/archive``（后端内部等价于 status=archived）。 */
export function archiveGoal(goalId: string): Promise<Goal> {
  return api.post<Goal>(`${MODULE_PATH}/goals/${idPath(goalId)}/archive`);
}

// ---------------------------------------------------------------------- 计划
/** ``GET /planning/plans?status=`` */
export function listPlans(status?: string | null): Promise<Plan[]> {
  return api.get<Plan[]>(`${MODULE_PATH}/plans`, { query: { status } });
}

/** ``POST /planning/plans`` → 201 */
export function createPlan(payload: PlanCreatePayload): Promise<Plan> {
  return api.post<Plan>(`${MODULE_PATH}/plans`, payload);
}

/** ``PATCH /planning/plans/{id}`` */
export function updatePlan(planId: string, payload: PlanPatchPayload): Promise<Plan> {
  return request<Plan>(`${MODULE_PATH}/plans/${idPath(planId)}`, {
    method: 'PATCH',
    json: payload,
  });
}

/** ``POST /planning/plans/{id}/archive``。 */
export function archivePlan(planId: string): Promise<Plan> {
  return api.post<Plan>(`${MODULE_PATH}/plans/${idPath(planId)}/archive`);
}

// ---------------------------------------------------------------------- 任务
export interface ListTaskParams {
  /** pending | in_progress | done | postponed | cancelled */
  status?: string | null;
  /** ISO datetime；只返回 ``due_at <= due_before``。 */
  due_before?: string | null;
}

/** ``GET /planning/tasks?status=&due_before=`` */
export function listTasks(params: ListTaskParams = {}): Promise<Task[]> {
  return api.get<Task[]>(`${MODULE_PATH}/tasks`, {
    query: { status: params.status ?? null, due_before: params.due_before ?? null },
  });
}

/** ``GET /planning/tasks/today``（今日 [00:00, 24:00) 内、未取消的任务）。 */
export function listTodayTasks(): Promise<Task[]> {
  return api.get<Task[]>(`${MODULE_PATH}/tasks/today`);
}

/** ``POST /planning/tasks`` → 201 */
export function createTask(payload: TaskCreatePayload): Promise<Task> {
  return api.post<Task>(`${MODULE_PATH}/tasks`, payload);
}

/** ``PATCH /planning/tasks/{id}``（注意：不能改 task_type）。 */
export function updateTask(taskId: string, payload: TaskPatchPayload): Promise<Task> {
  return request<Task>(`${MODULE_PATH}/tasks/${idPath(taskId)}`, {
    method: 'PATCH',
    json: payload,
  });
}

/**
 * 完成任务，可带真实耗时（秒）。
 *
 * ``POST /planning/tasks/{id}/complete`` 的 body 是 ``TaskCompleteIn { duration_sec }``
 * （``app/modules/planning/schemas.py``）：后端用它写当天 ``used_minutes``，并更新该
 * ``task_type`` 的耗时 EMA（6.2.3 时间账本）。不填耗时就不带 body，任务照常完成、
 * 账本不变（后端 ``body: TaskCompleteIn | None = None``）。
 */
export function completeTask(task: Task, durationSec: number | null): Promise<Task> {
  const seconds =
    durationSec === null || !Number.isFinite(durationSec)
      ? null
      : Math.min(24 * 3600, Math.max(0, Math.round(durationSec)));

  return request<Task>(`${MODULE_PATH}/tasks/${idPath(task.task_id)}/complete`, {
    method: 'POST',
    json: seconds === null ? undefined : { duration_sec: seconds },
  });
}

/** ``POST /planning/tasks/{id}/postpone?reason=``（确定性的 6.6 顺延规则）。 */
export function postponeTask(taskId: string, reason = 'user'): Promise<TaskPostponeResult> {
  return api.post<TaskPostponeResult>(`${MODULE_PATH}/tasks/${idPath(taskId)}/postpone`, undefined, {
    query: { reason },
  });
}

// ---------------------------------------------------------------------- 容量
/** ``GET /planning/capacity/today`` */
export function getCapacityToday(): Promise<Capacity> {
  return api.get<Capacity>(`${MODULE_PATH}/capacity/today`);
}

/**
 * ``POST /planning/capacity/allocate``（触发一次确定性分配）。
 *
 * 后端把 body 声明为必填模型（``CapacityAllocateIn``），所以显式发 ``{}``：
 * 两种字段都可省略，表示「用今天的候选任务 + 配置里的配额」重新分配。
 */
export function allocateCapacity(): Promise<CapacityAllocateResult> {
  return api.post<CapacityAllocateResult>(`${MODULE_PATH}/capacity/allocate`, {});
}

// ---------------------------------------------------------------------- 考试
/**
 * ``GET /planning/exams`` → ``ExamOut[]``（``subject / exam_date / note``）。
 *
 * 页面仍用 ``format.parseExams`` 做宽容归一化，并在 404/405/501 时隐藏倒计时卡片
 * （``isEndpointMissing``）——老后端没挂这个路由时整页照常可用。
 */
export function listExams(): Promise<ExamRecord[]> {
  return api.get<ExamRecord[]>(`${MODULE_PATH}/exams`);
}

/** ``POST /planning/exams`` → 201 ``ExamOut``（``ExamCreate``：subject 必填）。 */
export function createExam(payload: ExamCreatePayload): Promise<ExamRecord> {
  return api.post<ExamRecord>(`${MODULE_PATH}/exams`, payload);
}

/** ``DELETE /planning/exams/{id}`` → 204。 */
export function deleteExam(examId: string): Promise<void> {
  return request<void>(`${MODULE_PATH}/exams/${idPath(examId)}`, { method: 'DELETE' });
}