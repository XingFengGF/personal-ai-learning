/**
 * tutor 模块的数据获取（后端挂载在 ``/api/v1/tutor``）。
 *
 * 字段与 ``backend/app/modules/tutor/schemas.py`` 逐字一致，只声明前端真正消费的字段。
 * 刻意不 import ``modules/questions/api``：feature 模块之间不互相依赖，只依赖 kernel。
 */
import { api } from '../../kernel/api/client';
import type { QuestionList } from '../../kernel/api/types';

const TUTOR_PATH = '/tutor';

/** 提示阶梯等级。L0 是强制起点，L4 只在 space 配置 ``max_hint_level>=4`` 时可用。 */
export type TutorHintLevel = 'L0' | 'L1' | 'L2' | 'L3' | 'L4';

/** ``SessionResponse`` */
export interface TutorSession {
  session_id: string;
  space_id: string;
  user_id: string;
  question_id: string | null;
  policy: string;
  solution_view: string;
  max_hint_level: number;
  current_hint_level: string;
  paused: boolean;
  status: string;
  no_progress_streak: number;
  hint_offered: boolean;
  hint_declined: boolean;
  auto_hint: boolean;
  viewed_solution_before_answer: boolean;
  force_e3: boolean;
  max_hint_level_used: string;
  /** E3 复测任务还没建成（planning 不可用），下个回合会重试。N1 */
  retest_pending: boolean;
  created_at: string | null;
  updated_at: string | null;
}

/** ``ProgressSchema``（每次回合返回的确定性判定） */
export interface TutorProgressVerdict {
  no_progress: boolean;
  reasons: string[];
  streak: number;
  escalated: boolean;
}

/** ``TurnResponse`` */
export interface TutorTurn {
  session_id: string;
  turn_id: string | null;
  reply: string;
  reply_source: string;
  hint_level: string;
  previous_hint_level: string;
  progress: TutorProgressVerdict;
  upgrade_offered: boolean;
  offered_level: string | null;
  evidence_type: string;
  e3_required: boolean;
  degraded: boolean;
  paused: boolean;
  force_e3: boolean;
}

/** ``ProgressResponse`` */
export interface TutorProgress {
  session_id: string;
  current_hint_level: string;
  no_progress_streak: number;
  total_no_progress_events: number;
  last_reason: string | null;
  paused: boolean;
  status: string;
}

/** ``SolutionResponse`` */
export interface TutorSolution {
  session_id: string;
  question_id: string | null;
  available: boolean;
  solution: string | null;
  solution_view: string;
  evidence_type: string;
  e3_required: boolean;
  retest_triggered: boolean;
  retest_reason: string | null;
}

/** ``RubricResponse`` */
export interface TutorRubric {
  session_id: string;
  root_cause_match: boolean;
  path_coherent: boolean;
  confidence: number;
  satisfied: boolean;
  degraded: boolean;
  hint_level: string;
  previous_hint_level: string;
  downgraded: boolean;
}

/**
 * ``TurnRequest``。除 ``message`` 外全部可选：
 * ``error_type`` / ``step_records`` / ``duration_ms`` / ``expected_duration_ms``
 * 参与三条「无进展」确定性判据，``submitted`` 缺省时由后端按前两者推断。
 */
export interface TutorTurnPayload {
  message: string;
  error_type?: string | null;
  step_records?: Array<Record<string, unknown>> | null;
  duration_ms?: number | null;
  expected_duration_ms?: number | null;
  submitted?: boolean | null;
}

/**
 * ``GET /questions/?view=student``（后端路由带尾斜杠，避免一次 307）。
 *
 * 导师选题只展示题干/题型/知识点，不需要标准答案；student 视图会把
 * ``answer`` 与 ``solution_steps`` 置空，避免在学生页面泄题。
 */
export function listTutorQuestions(limit = 20): Promise<QuestionList> {
  return api.get<QuestionList>('/questions/', {
    query: { limit, offset: 0, view: 'student' },
  });
}

/**
 * ``POST /tutor/sessions``——``question_id`` 为空 = 自由提问（不绑题目）。
 * 后端对它做可见性校验，不存在时返回 ``question_not_found``。
 */
export function createTutorSession(questionId: string | null = null): Promise<TutorSession> {
  return api.post<TutorSession>(`${TUTOR_PATH}/sessions`, { question_id: questionId });
}

/** ``GET /tutor/sessions/{id}`` */
export function getTutorSession(sessionId: string): Promise<TutorSession> {
  return api.get<TutorSession>(`${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}`);
}

/** ``POST /tutor/sessions/{id}/turn`` */
export function sendTutorTurn(sessionId: string, payload: TutorTurnPayload): Promise<TutorTurn> {
  return api.post<TutorTurn>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/turn`,
    payload,
  );
}

/**
 * ``POST /tutor/sessions/{id}/hint/accept``——body 可空。
 * 只有升到 L4 需要显式 ``target_level``；其余传 ``{}`` 让后端按下一级处理。
 */
export function acceptTutorHint(
  sessionId: string,
  targetLevel?: string | null,
): Promise<TutorTurn> {
  const body = targetLevel ? { target_level: targetLevel } : {};
  return api.post<TutorTurn>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/hint/accept`,
    body,
  );
}

/** ``POST /tutor/sessions/{id}/hint/decline``——拒绝后同一题不再自动询问。 */
export function declineTutorHint(sessionId: string): Promise<TutorSession> {
  return api.post<TutorSession>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/hint/decline`,
  );
}

/** ``POST /tutor/sessions/{id}/pause``——``paused`` 缺省为 true（关闭自动干预）。 */
export function pauseTutorSession(sessionId: string, paused: boolean): Promise<TutorSession> {
  return api.post<TutorSession>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/pause`,
    { paused },
  );
}

/**
 * ``POST /tutor/sessions/{id}/solution``——按 ``solution_view`` 校验；
 * 不满足条件时返回 403 ``solution_not_available``（details 里有 reason）；
 * 会话已关闭 409 ``session_closed``；没有可看的解析 409 ``solution_unavailable``
 * （此时后端不记「看过答案」）；题库读不到 503 ``question_unavailable``。
 */
export function viewTutorSolution(sessionId: string): Promise<TutorSolution> {
  return api.post<TutorSolution>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/solution`,
  );
}

/** ``GET /tutor/sessions/{id}/progress`` */
export function getTutorProgress(sessionId: string): Promise<TutorProgress> {
  return api.get<TutorProgress>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/progress`,
  );
}

/** ``POST /tutor/sessions/{id}/rubric`` */
export function submitTutorRubric(
  sessionId: string,
  selfExplanation: string,
): Promise<TutorRubric> {
  return api.post<TutorRubric>(
    `${TUTOR_PATH}/sessions/${encodeURIComponent(sessionId)}/rubric`,
    { self_explanation: selfExplanation },
  );
}