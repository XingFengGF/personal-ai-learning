/**
 * diagnosis 模块的 API 层：后端 7 条路由（``app/modules/diagnosis/api.py``）。
 *
 * 约定与其它模块一致：只用 ``kernel/api/client`` 的 ``api.get/post``，
 * 路径相对 ``VITE_API_BASE_URL``（默认 ``/api/v1``），所以这里写 ``/diagnosis/...``。
 *
 * 注意：
 * - ``next-question`` 在「已经没有可出的题」时返回 ``200 null``（后端
 *   ``response_model=QuestionOut | None``），调用方必须处理 ``null``；
 * - 会话结束（手动停诊或触发停诊规则）后，``session.status !== 'active'``，
 *   ``next-question`` / ``answer`` 会返回 409 ``diagnosis_session_not_active``；
 * - ``GET .../verdict`` 对 active 会话也会算一份 provisional 结论，不强制先停诊。
 */
import { ApiError, api } from '../../kernel/api/client';

const MODULE_PATH = '/diagnosis';

/** 把任意异常归一成 ``ApiError``（手动请求的 catch 用；同时保住 code 供 toast 展示）。 */
export function asApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError({
    status: 0,
    code: 'unexpected_error',
    message: error instanceof Error ? error.message : String(error),
  });
}

/** 会话状态：``active`` = 进行中；结束（停诊/规则触发）后为 ``stopped``。 */
export type DiagnosisSessionStatus = 'active' | 'stopped' | string;

/** ``SessionOut`` 的前端投影（只声明页面消费的字段）。 */
export interface DiagnosisSession {
  session_id: string;
  space_id: string;
  user_id: string;
  stage_tag: string;
  status: DiagnosisSessionStatus;
  /** 题量预算，默认 20（后端 ``DEFAULT_QUESTION_BUDGET``）。 */
  question_budget: number;
  /** 已出/已答题数，进度分子。 */
  asked_count: number;
  /** 同一 space + 用户 + 学段的最大会话数（后端默认 3）。 */
  max_sessions: number;
  started_at: string;
  ended_at: string | null;
  /** 结论是否为「暂定」（证据不足时后端置 true）。 */
  provisional: boolean;
  /** 停诊原因，见 ``format.ts`` 的 ``stopReasonLabel``。 */
  stopped_reason: string | null;
  /** 后端把结论 JSON 冗余存在会话行上，可能为 null；页面以 ``GET .../verdict`` 为准。 */
  verdict: Record<string, unknown> | null;
}

/** ``QuestionOut``：下一题投影。 */
export interface DiagnosisQuestion {
  question_id: string;
  version: number;
  stem: string;
  question_type: string;
  difficulty: number | null;
  knowledge_point_ids: string[];
  /** 选题时的预测通过概率（用于展示难度，不是判定结果）。 */
  predicted_probability: number;
}

/** ``AnswerIn``：一题作答。证据类型由后端固定为 E1 / L0。 */
export interface DiagnosisAnswerPayload {
  question_id: string;
  is_correct: boolean;
  duration_ms: number | null;
}

/** ``AnswerOut``：作答结果 + 是否已触发停诊。 */
export interface DiagnosisAnswerResult {
  session: DiagnosisSession;
  stopped: boolean;
  stop_reason: string | null;
  question_id: string;
  is_correct: boolean;
}

/** 三档结论：不含百分比语义，只给粗分类。 */
export type DiagnosisLevel = 'likely_mastered' | 'likely_unmastered' | 'unsure' | string;

/** ``VerdictEntryOut``：单知识点结论。 */
export interface DiagnosisVerdictEntry {
  knowledge_point_id: string;
  level: DiagnosisLevel;
  /** 后端内部估计值，仅用于展示「置信/不确定」细节，不当百分比展示。 */
  mastery_estimate: number;
  uncertainty: number;
  is_provisional: boolean;
  unstable: boolean;
}

/** ``VerdictOut``：会话结论。 */
export interface DiagnosisVerdict {
  session_id: string;
  status: DiagnosisSessionStatus;
  provisional: boolean;
  stopped_reason: string | null;
  end_reason: string | null;
  entries: DiagnosisVerdictEntry[];
}

function sessionPath(sessionId: string): string {
  return `${MODULE_PATH}/sessions/${encodeURIComponent(sessionId)}`;
}

/** ``POST /diagnosis/sessions`` —— 新建诊断会话（``stage_tag`` 省略取当前 space 学段）。 */
export function createDiagnosisSession(
  stageTag: string | null = null,
): Promise<DiagnosisSession> {
  return api.post<DiagnosisSession>(`${MODULE_PATH}/sessions`, {
    stage_tag: stageTag,
  });
}

/** ``GET /diagnosis/sessions/{id}`` */
export function getDiagnosisSession(sessionId: string): Promise<DiagnosisSession> {
  return api.get<DiagnosisSession>(sessionPath(sessionId));
}

/** ``GET /diagnosis/sessions/{id}/next-question`` —— 没有可出的题时返回 ``null``。 */
export function getNextQuestion(sessionId: string): Promise<DiagnosisQuestion | null> {
  return api.get<DiagnosisQuestion | null>(`${sessionPath(sessionId)}/next-question`);
}

/** ``POST /diagnosis/sessions/{id}/answer`` */
export function answerQuestion(
  sessionId: string,
  payload: DiagnosisAnswerPayload,
): Promise<DiagnosisAnswerResult> {
  return api.post<DiagnosisAnswerResult>(`${sessionPath(sessionId)}/answer`, payload);
}

/** ``POST /diagnosis/sessions/{id}/stop`` —— 幂等：已结束的会话再停一次直接回当前投影。 */
export function stopDiagnosisSession(sessionId: string): Promise<DiagnosisSession> {
  return api.post<DiagnosisSession>(`${sessionPath(sessionId)}/stop`);
}

/** ``GET /diagnosis/sessions/{id}/verdict`` */
export function getDiagnosisVerdict(sessionId: string): Promise<DiagnosisVerdict> {
  return api.get<DiagnosisVerdict>(`${sessionPath(sessionId)}/verdict`);
}

export { MODULE_PATH, api };