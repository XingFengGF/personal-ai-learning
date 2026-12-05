/**
 * projects 模块的 DTO 投影（与 ``backend/app/modules/projects/schemas.py`` 逐字对齐）。
 *
 * 约定：
 * - 字段名与 Pydantic 模型完全一致，不做 camelCase 转换；
 * - 后端 ``extra="forbid"``：请求体只能出现 schema 声明过的键，因此 payload 类型
 *   用 ``?`` 精确表达「可选」而不是「随便多传」；
 * - ``evidence`` / ``metadata`` 是 JSONB，一律用 ``Record<string, unknown>``，
 *   由调用方类型守卫收窄，避免 ``any``。
 */

/** ``projects.status``：active → completed → archived；completed 可回退 active。 */
export type ProjectStatus = 'active' | 'completed' | 'archived';

/** ``project_milestones.status``：pending → completed（终态）。 */
export type MilestoneStatus = 'pending' | 'completed';

/** 完成里程碑只允许 E6（项目/实践成果）证据。 */
export type ProjectEvidenceType = 'E6';

// -------------------------------------------------------------------- 项目

/** ``ProjectOut``：列表 / 详情 / 写回同一形状。 */
export interface Project {
  id: string;
  space_id: string;
  user_id: string;
  title: string;
  description: string | null;
  status: string;
  project_type: string;
  github_url: string | null;
  started_at: string | null;
  completed_at: string | null;
  /** ORM 属性叫 ``project_metadata``，对外契约统一叫 ``metadata``。 */
  metadata: Record<string, unknown>;
  milestones_total: number;
  milestones_completed: number;
  /** 0～1 的完成度（无里程碑时为 0）。 */
  progress: number;
  created_at: string;
  updated_at: string;
}

/** ``ProjectListOut``：分页信封。 */
export interface ProjectList {
  items: Project[];
  total: number;
  limit: number;
  offset: number;
}

/** ``ProjectCreateIn``：初始状态只能是 ``active``，故不提供 status 字段。 */
export interface ProjectCreatePayload {
  title: string;
  description?: string | null;
  project_type?: string;
  github_url?: string | null;
  started_at?: string | null;
  metadata?: Record<string, unknown>;
}

/**
 * ``ProjectPatchIn``：局部更新。
 *
 * 注意 ``*_clear_*`` 三个开关：后端要求「清空可空字段」用显式布尔，
 * 传 ``null`` 在 ``exclude_unset`` 语义下等于「不改」。
 */
export interface ProjectPatchPayload {
  title?: string;
  description?: string | null;
  status?: ProjectStatus;
  project_type?: string;
  github_url?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  metadata?: Record<string, unknown>;
  clear_github_url?: boolean;
  clear_started_at?: boolean;
  clear_completed_at?: boolean;
}

// ------------------------------------------------------------------ 里程碑

/** ``MilestoneOut``：``order`` 对应 ORM 的 ``order_index``。 */
export interface Milestone {
  id: string;
  project_id: string;
  title: string;
  description: string | null;
  status: string;
  target_date: string | null;
  completed_at: string | null;
  evidence: Record<string, unknown>;
  order: number;
  created_at: string;
  updated_at: string;
}

/** ``MilestoneCreateIn``：``order`` 省略时后端追加到末尾。 */
export interface MilestoneCreatePayload {
  title: string;
  description?: string | null;
  target_date?: string | null;
  order?: number;
}

/** ``MilestonePatchIn``：**不允许**直接把状态改成 completed（要调 complete）。 */
export interface MilestonePatchPayload {
  title?: string;
  description?: string | null;
  target_date?: string | null;
  order?: number;
  clear_target_date?: boolean;
}

/** ``MilestoneCompleteIn``：落 E6 证据；``objective`` 决定权重 0.85 / 0.60。 */
export interface MilestoneCompletePayload {
  evidence_type?: ProjectEvidenceType;
  step_records?: Record<string, unknown>;
  objective?: boolean;
  evidence?: Record<string, unknown>;
  note?: string | null;
}

// -------------------------------------------------------------------- 概览

/** ``NextMilestoneOut``：summary 里「下一个待办里程碑」的轻量投影。 */
export interface NextMilestone {
  id: string;
  title: string;
  status: string;
  target_date: string | null;
  order: number;
}

/** ``ProjectSummaryOut``：进度 + E6 证据计数 + 时间线。 */
export interface ProjectSummary {
  project_id: string;
  space_id: string;
  user_id: string;
  title: string;
  status: string;
  project_type: string;
  github_url: string | null;
  milestones_total: number;
  milestones_completed: number;
  milestones_pending: number;
  progress: number;
  evidence_counts: Record<string, number>;
  started_at: string | null;
  completed_at: string | null;
  last_milestone_completed_at: string | null;
  next_milestone: NextMilestone | null;
  created_at: string;
  updated_at: string;
}

/** ``DeleteOut``。 */
export interface DeleteOut {
  deleted: boolean;
  id: string;
}