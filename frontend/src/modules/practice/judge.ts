/**
 * 本地判分（只做「选择题/填空/数值」这类可自动比对的题）。
 *
 * 后端在 ``AttemptCreate`` 里要求客户端给 ``is_correct``，且不接受
 * ``evidence_weight``（权重由后端按六档表权威填充）。所以判分必须在前端完成，
 * 但对**无法自动判分**的题（证明/论述）不假装判分——返回 ``gradable:false``，
 * 由用户自评，界面会显式说明这是自评。
 */

export interface JudgeResult {
  gradable: boolean;
  correct: boolean;
  /** 用于展示的标准答案（多值时用 " / " 连接）。 */
  expected: string | null;
}

const PRIMARY_KEYS = ['value', 'values', 'answer', 'correct'] as const;
const FALLBACK_KEYS = ['text'] as const;

/** ``answer`` 只有是普通对象时才谈得上「有没有标准答案」。 */
function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function normalize(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/\u3000/g, ' ')
    .replace(/\s+/g, '')
    .replace(/[。．]$/, '');
}

function toNumber(value: string): number | null {
  const trimmed = value.trim();
  if (!/^[-+]?\d+(?:\.\d+)?$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

function collect(raw: unknown, into: string[]): void {
  if (typeof raw === 'string' || typeof raw === 'number') {
    const text = String(raw).trim();
    if (text) into.push(text);
    return;
  }
  if (Array.isArray(raw)) {
    for (const item of raw) collect(item, into);
  }
}

/** 取标准答案候选值；有主字段就不混入 ``text``（避免把解析当答案比较）。 */
function extractExpectedAnswers(answer: Record<string, unknown>): string[] {
  const collected: string[] = [];
  for (const key of PRIMARY_KEYS) {
    if (key in answer) collect(answer[key], collected);
  }
  if (collected.length === 0) {
    for (const key of FALLBACK_KEYS) {
      if (key in answer) collect(answer[key], collected);
    }
  }
  return Array.from(new Set(collected));
}

export function judgeAnswer(answer: unknown, response: string): JudgeResult {
  // 取题响应里的 ``answer`` 可能缺失（A3 契约把标准答案从学生视图里摘掉后就是
  // 这种情况）：此时**不能**假装判分，返回 ``gradable:false`` 交给用户自评。
  if (!isPlainRecord(answer)) {
    return { gradable: false, correct: false, expected: null };
  }
  // 带 rubric 的题（论述 / 简答）按「评分要点」判分，本地字符串相等比对一定会误判，
  // 宁可交给用户自评，也不给一个看起来权威的错判。
  if ('rubric' in answer) {
    return { gradable: false, correct: false, expected: null };
  }
  const candidates = extractExpectedAnswers(answer);
  if (candidates.length === 0) {
    return { gradable: false, correct: false, expected: null };
  }

  const normalizedResponse = normalize(response);
  if (!normalizedResponse) {
    return { gradable: true, correct: false, expected: candidates.join(' / ') };
  }

  const responseNumber = toNumber(response);
  const correct = candidates.some((candidate) => {
    if (normalize(candidate) === normalizedResponse) return true;
    const candidateNumber = toNumber(candidate);
    return (
      candidateNumber !== null &&
      responseNumber !== null &&
      Math.abs(candidateNumber - responseNumber) < 1e-9
    );
  });

  return { gradable: true, correct, expected: candidates.join(' / ') };
}