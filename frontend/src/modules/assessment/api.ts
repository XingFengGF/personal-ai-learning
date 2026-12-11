/**
 * assessment 模块的数据层：全部请求都走 ``kernel/api/client``。
 *
 * 后端契约（``backend/app/modules/assessment/api.py`` / ``schemas.py``）：
 * - ``GET  /assessment``                       列表（kind / status / limit / offset）
 * - ``POST /assessment``                       创建 ``{kind,title?,subject?,knowledge_point_ids?,time_limit_minutes?}``
 * - ``GET  /assessment/{id}``                  详情（含题目状态；已交卷时带报告）
 * - ``POST /assessment/{id}/start``            draft → active（幂等）
 * - ``POST /assessment/{id}/answer``           ``{question_id,answer,duration_ms?}``
 * - ``POST /assessment/{id}/submit?force=``    交卷 / 强制交卷
 * - ``GET  /assessment/{id}/report``           报告（未交卷 → 409 ``assessment_report_not_ready``）
 *
 * 详情里的 ``items`` 只给题干与题型，**不含选项**；选项要按 ``question_id`` 调
 * ``GET /questions/{id}?view=student`` 补齐（只读，不影响证据链；student 视图
 * 会把标准答案 ``answer`` 与 ``solution_steps`` 置空，作答前不泄题）。
 */
import { api } from '../../kernel/api/client';

export type AssessmentKind = 'capability' | 'mock_exam';
export type AssessmentStatus = 'draft' | 'active' | 'submitted' | 'graded';

/** 测评内一道题（``AssessmentItemOut``，不含标准答案）。 */
export interface AssessmentItem {
  item_id: string;
  question_id: string;
  order: number;
  score: number;
  /** 交卷前恒为 ``null``（作答阶段不判分，避免泄题）。 */
  is_correct: boolean | null;
  answer: unknown;
  duration_ms: number | null;
  answered: boolean;
  stem: string | null;
  question_type: string | null;
}

/** 知识点掌握变化（``KnowledgeChangeOut``）。 */
export interface KnowledgeChange {
  knowledge_point_id: string;
  /** V1 里与 ``knowledge_point_id`` 相同（知识点即能力维度）。 */
  capability_id: string;
  before_score: number | null;
  after_score: number;
  delta: number | null;
  correct: number;
  total: number;
  accuracy: number;
}

/** 能力雷达的一个点（``CapabilityRadarOut``）。 */
export interface CapabilityRadarPoint {
  capability_id: string;
  score: number;
  level: string;
  uncertainty: number;
  correct: number;
  total: number;
}

/** ``AssessmentReportOut``。 */
export interface AssessmentReport {
  assessment_id: string;
  kind: string;
  status: string;
  /** 小样本 + 规则判分，未做统计校准。 */
  provisional: boolean;
  total_score: number;
  max_score: number;
  accuracy: number | null;
  graded_count: number;
  pending_review_count: number;
  unanswered_count: number;
  expired: boolean;
  generated_at: string;
  knowledge_changes: KnowledgeChange[];
  capability_radar: CapabilityRadarPoint[];
  weak_points: CapabilityRadarPoint[];
}

/** ``AssessmentOut``（列表项）。 */
export interface Assessment {
  assessment_id: string;
  space_id: string;
  user_id: string;
  kind: string;
  title: string;
  stage_tag: string;
  subject: string;
  status: string;
  config: Record<string, unknown>;
  score: number | null;
  question_count: number;
  answered_count: number;
  deadline_at: string | null;
  started_at: string | null;
  submitted_at: string | null;
  graded_at: string | null;
  created_at: string;
  updated_at: string;
}

/** ``AssessmentDetailOut``。 */
export interface AssessmentDetail extends Assessment {
  items: AssessmentItem[];
  report: AssessmentReport | null;
}

export interface AssessmentListResponse {
  items: Assessment[];
  total: number;
  limit: number;
  offset: number;
}

export interface AssessmentCreatePayload {
  kind: AssessmentKind;
  title?: string;
  subject?: string;
  knowledge_point_ids?: string[];
  time_limit_minutes?: number;
}

export interface AssessmentAnswerPayload {
  question_id: string;
  answer: unknown;
  duration_ms?: number;
}

export interface AssessmentListParams {
  kind?: AssessmentKind | '';
  status?: AssessmentStatus | '';
  limit?: number;
  offset?: number;
}

/**
 * 补齐题目详情用的最小投影。
 *
 * ``GET /questions/{id}?view=student`` 返回的字段远多于这里声明的（见 kernel
 * ``Question``），前端只消费「题干 / 选项 / 题型 / 知识点」；student 视图下
 * ``answer`` / ``solution_steps`` 为空，后续字段忽略即可。
 */
export interface AssessmentQuestion {
  question_id: string;
  question_type: string;
  stem: string;
  options: unknown;
  knowledge_point_ids?: string[];
}

const MODULE_PATH = '/assessment';

/** ``GET /assessment``。 */
export function listAssessments(
  params: AssessmentListParams = {},
): Promise<AssessmentListResponse> {
  return api.get<AssessmentListResponse>(MODULE_PATH, {
    query: {
      kind: params.kind || undefined,
      status: params.status || undefined,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
    },
  });
}

/** ``POST /assessment``（创建后是 ``draft``，需要再调 start）。 */
export function createAssessment(payload: AssessmentCreatePayload): Promise<AssessmentDetail> {
  return api.post<AssessmentDetail>(MODULE_PATH, payload);
}

/** ``GET /assessment/{id}``。 */
export function getAssessment(assessmentId: string): Promise<AssessmentDetail> {
  return api.get<AssessmentDetail>(`${MODULE_PATH}/${encodeURIComponent(assessmentId)}`);
}

/** ``POST /assessment/{id}/start``。 */
export function startAssessment(assessmentId: string): Promise<AssessmentDetail> {
  return api.post<AssessmentDetail>(
    `${MODULE_PATH}/${encodeURIComponent(assessmentId)}/start`,
    undefined,
  );
}

/** ``POST /assessment/{id}/answer``。 */
export function answerAssessment(
  assessmentId: string,
  payload: AssessmentAnswerPayload,
): Promise<AssessmentDetail> {
  return api.post<AssessmentDetail>(
    `${MODULE_PATH}/${encodeURIComponent(assessmentId)}/answer`,
    payload,
  );
}

/**
 * ``POST /assessment/{id}/submit``。
 *
 * ``force=true`` 用于「已超过时限但用户确认交卷」；后端默认对超时返回 409
 * ``assessment_time_limit_exceeded``。
 */
export function submitAssessment(
  assessmentId: string,
  force = false,
): Promise<AssessmentDetail> {
  return api.post<AssessmentDetail>(
    `${MODULE_PATH}/${encodeURIComponent(assessmentId)}/submit`,
    undefined,
    { query: force ? { force: true } : undefined },
  );
}

/** ``GET /assessment/{id}/report``（未交卷 → 409）。 */
export function getAssessmentReport(assessmentId: string): Promise<AssessmentReport> {
  return api.get<AssessmentReport>(
    `${MODULE_PATH}/${encodeURIComponent(assessmentId)}/report`,
  );
}

/**
 * ``GET /questions/{id}?view=student``——只读补齐题干与选项（详情接口不返回选项）。
 *
 * 学生视图不返回标准答案/解析，作答阶段拿不到答案；交卷后的结果由
 * ``GET /assessment/{id}`` / ``GET /assessment/{id}/report`` 提供。
 */
export function getAssessmentQuestion(questionId: string): Promise<AssessmentQuestion> {
  // 学生视图：取题响应不能带标准答案，判分只发生在交卷后。
  return api.get<AssessmentQuestion>(`/questions/${encodeURIComponent(questionId)}`, {
    query: { view: 'student' },
  });
}

/** 错误是否命中后端某个业务 code（用于 409 分支）。 */
export function hasErrorCode(error: { code?: string | null } | null | undefined, code: string): boolean {
  return (error?.code ?? '') === code;
}

export { MODULE_PATH, api };