/**
 * 提交 payload 的构造：从页面里抽出来，单独可测。
 *
 * 为什么单独成文件：这几条规则都是「证据完整性」规则，一旦回归，后端记账就错了，
 * 而它们又很容易在改 UI 时被顺手改掉（历史上就发生过：重试时把「看过解析」洗掉、
 * 同题重答没标 ``is_retest``，于是第二次被当成全新作答、拿满权重）。抽成纯函数后，
 * 页面只负责取值，规则本身有单测兜底。
 *
 * 口径提醒（读后端 ``attempts/service.py:97-127`` + ``estimator.py`` 得来，别想当然）：
 * 复测**不是**「不计入」——后端没有按题目去重，它照样是一条作答、仍会进后验，
 * 只是 ``weight_source=degraded`` 让权重 −0.10（E1 → 0.90）。所以页面文案只能说
 * 「降权」，不能说「不会被当成独立证据」。
 */
import type {
  AttemptAnswerPayload,
  AttemptCreatePayload,
  EvidenceType,
  HintLevel,
} from '../../kernel/api/types';

/** 复测降权标记：后端见到 ``is_retest`` + 该标记 → ``weight_source=degraded``。 */
export const RETEST_DEGRADED_MARKER = 'retest_degraded';

/**
 * 取题响应里的 ``answer`` 是否已被后端按学生视图脱敏。
 *
 * A3 契约下 ``view=student`` 返回 ``answer: {}``；空对象 / 空数组 / 空串 / 缺失
 * 都视为「前端拿不到标准答案」。这不是在猜后端版本，而是决定**判分放哪**：
 * 脱敏了就必须把作答原文交给服务端判，没脱敏才允许继续用本地 ``judgeAnswer``。
 */
export function isAnswerScrubbed(answer: unknown): boolean {
  if (answer === null || answer === undefined) return true;
  if (typeof answer === 'string') return answer.trim() === '';
  if (Array.isArray(answer)) return answer.length === 0;
  if (typeof answer === 'object') {
    return Object.keys(answer as Record<string, unknown>).length === 0;
  }
  return false;
}

export interface AttemptPayloadInput {
  questionId: string;
  questionVersion: number;
  evidenceType: EvidenceType;
  hintLevelUsed: HintLevel;
  clientAttemptId: string;
  isCorrect: boolean;
  viewedSolutionBeforeAnswer: boolean;
  durationMs: number;
  expectedDurationMs: number;
  /** 用户填的错误类型；只有答错时才允许进入 payload（答对时它是「对错预言机」）。 */
  errorType: string;
  /** 上一次已入账的 attempt_id；非空即「同题复测」。 */
  retestOf: string | null;
}

export type AttemptPayload = AttemptCreatePayload & { expected_duration_ms: number };

/** 服务端判分路径的入参：没有 ``isCorrect``，只有作答原文与自评标记。 */
export interface GradedAttemptPayloadInput {
  questionId: string;
  questionVersion: number;
  evidenceType: EvidenceType;
  hintLevelUsed: HintLevel;
  clientAttemptId: string;
  /** 学生原始作答，原样交给后端判分。 */
  submittedAnswer: unknown;
  /** 无法自动判分时用户的自我判定（true = 自评答对）；true 只写低权重 E3。 */
  selfReport: boolean;
  viewedSolutionBeforeAnswer: boolean;
  durationMs: number;
  expectedDurationMs: number;
  errorType: string;
  retestOf: string | null;
  /** 关联的计划任务 / 导师会话；没有就省略，避免发空串污染后端字段。 */
  taskId?: string | null;
  tutorSessionId?: string | null;
}

export type GradedAttemptPayload = AttemptAnswerPayload & { expected_duration_ms: number };

/**
 * 构造服务端判分 payload。
 *
 * 与 :func:`buildAttemptPayload` 的分工：后者是「后端还没上 A3、题目答案仍在前端」
 * 时的离线兜底（带 ``is_correct``）；这里只交作答原文，对错由后端判定，
 * 因此**不能**出现 ``is_correct``——否则前端又成了判分权威。
 */
export function buildGradedPayload(input: GradedAttemptPayloadInput): GradedAttemptPayload {
  const trimmedErrorType = input.errorType.trim();
  return {
    question_id: input.questionId,
    question_version: input.questionVersion,
    evidence_type: input.evidenceType,
    hint_level_used: input.hintLevelUsed,
    client_attempt_id: input.clientAttemptId,
    submitted_answer: input.submittedAnswer,
    self_report: input.selfReport,
    viewed_solution_before_answer: input.viewedSolutionBeforeAnswer,
    duration_ms: input.durationMs,
    expected_duration_ms: input.expectedDurationMs,
    // 复测口径与旧路径一致：挂 parent + 降权标记，后端据此写 weight_source=degraded。
    ...(input.retestOf !== null
      ? {
          is_retest: true,
          parent_attempt_id: input.retestOf,
          step_records: { [RETEST_DEGRADED_MARKER]: true },
        }
      : {}),
    // 新路径由服务端判分，错误类型只是诊断信息；前端不掌握对错，也就无法按对错过滤。
    ...(trimmedErrorType !== '' ? { error_type: trimmedErrorType } : {}),
    ...(input.taskId ? { task_id: input.taskId } : {}),
    ...(input.tutorSessionId ? { tutor_session_id: input.tutorSessionId } : {}),
  };
}

export function buildAttemptPayload(input: AttemptPayloadInput): AttemptPayload {
  const trimmedErrorType = input.errorType.trim();
  return {
    question_id: input.questionId,
    question_version: input.questionVersion,
    evidence_type: input.evidenceType,
    hint_level_used: input.hintLevelUsed,
    client_attempt_id: input.clientAttemptId,
    is_correct: input.isCorrect,
    viewed_solution_before_answer: input.viewedSolutionBeforeAnswer,
    duration_ms: input.durationMs,
    expected_duration_ms: input.expectedDurationMs,
    // 同题重答必须标复测并挂 parent：不标的话后端完全不知道这是第二次尝试
    // （它不按 question 去重），这条会拿满权重入账。标了也只是 −0.10，不是免计。
    // 后端规则：``is_retest=True`` 时 ``parent_attempt_id`` 必填
    // （attempts/evidence.py:101），带 ``retest_degraded`` 标记时按复测降权
    // （attempts/service.py:97-127）。
    ...(input.retestOf !== null
      ? {
          is_retest: true,
          parent_attempt_id: input.retestOf,
          step_records: { [RETEST_DEGRADED_MARKER]: true },
        }
      : {}),
    // 答对时绝不带 error_type：否则「填了错误类型/没填」本身就成了对错侧信道。
    ...(trimmedErrorType !== '' && !input.isCorrect ? { error_type: trimmedErrorType } : {}),
  };
}

/**
 * 点「再试一次」之后，下一次提交该挂到哪条作答上、要不要进入复测态。
 *
 * - 刚入账成功：``parent`` = 该 ``attempt_id``，``armed`` = true → 下次提交带 ``is_retest``。
 * - 只有离线记录（没有服务端 id）：两者都是 ``null``/``false``，绝不伪造复测
 *   （后端 ``is_retest=True`` 时 parent 必填，会 422）。
 *
 * 抽成纯函数是为了能被单测锁住：这段状态机一旦回退成「提交成功就进复测态」，
 * 页面会在**第一次**作答后自称复测，与结果卡的「独立证据」自相矛盾。
 */
export function retestPlan(resultAttemptId: string | null): {
  parent: string | null;
  armed: boolean;
} {
  return resultAttemptId === null
    ? { parent: null, armed: false }
    : { parent: resultAttemptId, armed: true };
}
