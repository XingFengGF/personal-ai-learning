/**
 * planning 模块的 DTO 投影。
 *
 * 字段名与后端 ``app/modules/planning/schemas.py`` 逐字一致（不做 camelCase 转换）。
 * 后端 ``extra="forbid"``：写接口的 payload 只能包含 schema 里声明过的键，
 * 因此这里的 Create/Patch 类型也刻意只列可写字段。
 */

// ---------------------------------------------------------------------- 目标
export interface Goal {
  id: string;
  space_id: string;
  user_id: string;
  title: string;
  description: string;
  /** long | stage | short */
  goal_type: string;
  /** 1（最高）～5（最低）；后端按 priority 升序返回。 */
  priority: number;
  target_date: string | null;
  /** active | achieved | archived */
  status: string;
  parent_goal_id: string | null;
  metadata: Record<string, unknown>;
  schema_version: number;
  created_at: string;
  updated_at: string;
}

/** ``POST /planning/goals``（GoalCreate，extra=forbid）。 */
export interface GoalCreatePayload {
  title: string;
  description?: string;
  goal_type?: string;
  priority?: number;
  target_date?: string | null;
  parent_goal_id?: string | null;
  metadata?: Record<string, unknown>;
}

/** ``PATCH /planning/goals/{id}``（GoalPatch，全部可选、extra=forbid）。 */
export interface GoalPatchPayload {
  title?: string;
  description?: string;
  goal_type?: string;
  priority?: number;
  target_date?: string | null;
  status?: string;
  parent_goal_id?: string | null;
  metadata?: Record<string, unknown>;
}

// ---------------------------------------------------------------------- 计划
export interface Plan {
  id: string;
  space_id: string;
  user_id: string;
  goal_id: string | null;
  title: string;
  start_date: string | null;
  end_date: string | null;
  /** active | completed | archived */
  status: string;
  config: Record<string, unknown>;
  schema_version: number;
  created_at: string;
  updated_at: string;
}

export interface PlanCreatePayload {
  title: string;
  goal_id?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  config?: Record<string, unknown>;
}

export interface PlanPatchPayload {
  title?: string;
  goal_id?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  status?: string;
  config?: Record<string, unknown>;
}

// ---------------------------------------------------------------------- 任务
export interface Task {
  task_id: string;
  user_id: string;
  title: string;
  /** new | review | ability | exam_prep | retest | other */
  task_type: string;
  due_at: string | null;
  /** pending | in_progress | done | postponed | cancelled */
  status: string;
  payload: Record<string, unknown>;
}

export interface TaskCreatePayload {
  title: string;
  task_type?: string;
  due_at?: string | null;
  payload?: Record<string, unknown>;
  plan_id?: string | null;
  goal_id?: string | null;
}

/** 注意：TaskPatch **没有** task_type（后端不支持改任务类型）。 */
export interface TaskPatchPayload {
  title?: string;
  due_at?: string | null;
  status?: string;
  payload?: Record<string, unknown>;
  plan_id?: string | null;
  goal_id?: string | null;
}

/** ``POST /tasks/{id}/postpone`` 的响应（TaskPostponeOut）。 */
export interface TaskPostponeResult {
  task: Task;
  target_due_at: string | null;
  postponed_count: number;
  /** 顺延 ≥3 次时为 true：需要重新协商负荷。 */
  load_renegotiation_required: boolean;
}

// ---------------------------------------------------------------------- 容量
export interface Capacity {
  day: string;
  user_id: string;
  allocated_new: number;
  allocated_review: number;
  allocated_other: number;
  total: number;
  used_minutes: number;
  quota: number;
  remaining: number;
  /** 调度器配置（daily_new_max / daily_review_max / daily_other_max / daily_quota…）。 */
  caps: Record<string, unknown>;
}

export interface CapacityCandidate {
  knowledge_point_id: string;
  due_at: string | null;
  priority: number;
  category: string;
  task_id: string | null;
}

/** ``POST /planning/capacity/allocate`` 的响应（CapacityAllocateOut）。 */
export interface CapacityAllocateResult {
  ledger: Capacity;
  allocated: CapacityCandidate[];
  deferred: CapacityCandidate[];
  counts: Record<string, number>;
  quota: number;
  weekly_ability_count: number;
}

// ---------------------------------------------------------------------- 考试
/**
 * 后端 ``ExamOut``（``GET /planning/exams``）。
 *
 * ``exam_date`` 是 pydantic ``date``，序列化为 ``YYYY-MM-DD``（没有时刻）。
 */
export interface ExamRecord {
  id: string;
  space_id: string;
  user_id: string;
  subject: string;
  exam_date: string;
  note: string;
  created_at: string;
}

/** 考试倒计时条目：``parseExams`` 归一化后的前端模型（``title`` 取后端的 subject）。 */
export interface ExamItem {
  id: string;
  title: string;
  /** ISO 时间串或 ``YYYY-MM-DD``（原样保留，展示时本地化）。 */
  exam_at: string;
  /** 原始数据是否带具体时刻（只有日期时展示成「日期」，不硬凑 00:00）。 */
  has_time: boolean;
  subject: string | null;
  note: string | null;
}

/** ``POST /planning/exams``（ExamCreate，extra=forbid；``subject`` 必填）。 */
export interface ExamCreatePayload {
  subject: string;
  /** ``YYYY-MM-DD``（pydantic ``date``）。 */
  exam_date: string;
  note?: string;
}