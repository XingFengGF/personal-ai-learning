/**
 * 本地判分（只做「选择题/填空/数值」这类可自动比对的题）。
 *
 * 后端在 ``AttemptCreate`` 里要求客户端给 ``is_correct``，且不接受
 * ``evidence_weight``（权重由后端按六档表权威填充）。所以判分必须在前端完成，
 * 但对**无法自动判分**的题（证明/论述）不假装判分——返回 ``gradable:false``，
 * 由用户自评，界面会显式说明这是自评。
 *
 * 键名与归一化口径对齐后端 ``questions/validators.py``（S3）：
 * - 参考答案取 ``expected/reference/target/solution/correct``；
 * - 候选值取 ``value/expression/expr/answer/text/result``；
 * - 文本用 NFKC + casefold + 空白折叠；
 * - 数值支持 ``a/b`` 分数（``1/2 ≡ 0.5``）。
 */

export interface JudgeResult {
  gradable: boolean;
  correct: boolean;
  /** 用于展示的标准答案（多值时用 " / " 连接）。 */
  expected: string | null;
}

/** 与后端 ``_REFERENCE_KEYS`` 对齐：标准答案的候选键。 */
const PRIMARY_KEYS = [
  'expected',
  'reference',
  'target',
  'solution',
  'correct',
] as const;
/** 与后端 ``_CANDIDATE_KEYS`` 对齐：候选答案键。 */
const VALUE_KEYS = ['value', 'values', 'expression', 'expr', 'answer', 'text', 'result'] as const;

/** ``answer`` 只有是普通对象时才谈得上「有没有标准答案」。 */
function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function normalize(value: string): string {
  // NFKC 折叠全/半角（后端 text_normalized 同款），再 casefold + 去空白。
  let folded: string;
  try {
    folded = value.normalize('NFKC');
  } catch {
    folded = value;
  }
  return folded
    .trim()
    .toLowerCase()
    .replace(/\u3000/g, ' ')
    .replace(/\s+/g, '')
    .replace(/[。．]$/, '');
}

/**
 * 解析数值或简单分数：``0.5`` / ``-2`` / ``1/2`` / ``-3/4``。
 * 与后端 ``Fraction`` 等价的浮点比较，避免把 ``1/2`` 判为非法输入。
 */
function toNumber(value: string): number | null {
  const trimmed = value.trim();
  const fraction = /^([-+]?\d+)\/(\d+)$/.exec(trimmed);
  if (fraction) {
    const numerator = Number(fraction[1]);
    const denominator = Number(fraction[2]);
    if (denominator === 0 || !Number.isFinite(numerator) || !Number.isFinite(denominator)) {
      return null;
    }
    return numerator / denominator;
  }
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

/**
 * 取标准答案：参考答案键优先；都没有时退回候选值键（部分题只写 ``answer``）。
 * 优先级与后端 ``_reference_expression`` → ``_candidate_expression`` 一致。
 */
function extractExpectedAnswers(answer: Record<string, unknown>): string[] {
  const collected: string[] = [];
  for (const key of [...PRIMARY_KEYS, ...VALUE_KEYS]) {
    if (key in answer) collect(answer[key], collected);
    if (collected.length > 0) break;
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
