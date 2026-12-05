/**
 * 展示层格式化。
 *
 * 后端把 ``options`` 声明成 ``Any``、``answer`` 声明成 ``dict``，内容随题型变化。
 * 前端不用 ``any`` 硬吃：统一走类型守卫，未知结构降级成 JSON 文本。
 */

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function pickString(record: Record<string, unknown>, keys: readonly string[]): string | null {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === 'string' && value.trim()) return value;
  }
  return null;
}

export interface NormalizedOption {
  key: string;
  label: string;
}

function renderScalar(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (value === null || value === undefined) return '';
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/** 把 ``options``（数组 / 对象 / 字符串）统一成 ``{key,label}[]``。 */
export function normalizeOptions(raw: unknown): NormalizedOption[] {
  if (raw === null || raw === undefined) return [];

  if (Array.isArray(raw)) {
    return raw.map((item, index) => {
      const fallbackKey = String.fromCharCode(65 + index);
      if (typeof item === 'string' || typeof item === 'number') {
        return { key: fallbackKey, label: String(item) };
      }
      if (isRecord(item)) {
        const key = pickString(item, ['key', 'id', 'option', 'code']) ?? fallbackKey;
        const label =
          pickString(item, ['text', 'label', 'content', 'value']) ?? renderScalar(item);
        return { key, label };
      }
      return { key: fallbackKey, label: renderScalar(item) };
    });
  }

  if (isRecord(raw)) {
    return Object.entries(raw).map(([key, value]) => ({ key, label: renderScalar(value) }));
  }

  return [{ key: 'A', label: renderScalar(raw) }];
}

export interface AnswerEntry {
  key: string;
  value: string;
}

/** 标准答案：可能是 ``{value:"A"}`` / ``{values:[...]}`` / 任意嵌套。 */
export function formatAnswer(answer: Record<string, unknown> | null | undefined): AnswerEntry[] {
  if (!answer) return [];
  return Object.entries(answer).map(([key, value]) => ({
    key,
    value: Array.isArray(value)
      ? value.map(renderScalar).join('、')
      : isRecord(value)
        ? JSON.stringify(value, null, 2)
        : renderScalar(value),
  }));
}

const ANSWER_KEY_LABELS: Record<string, string> = {
  value: '答案',
  values: '答案',
  answer: '答案',
  correct: '正确答案',
  choices: '选项',
  text: '文本',
};

export function answerKeyLabel(key: string): string {
  return ANSWER_KEY_LABELS[key] ?? key;
}

/** 解析步骤：优先取文本字段，取不到就展示原始 JSON。 */
export function formatSolutionSteps(steps: ReadonlyArray<Record<string, unknown>>): string[] {
  return steps.map((step) => {
    const text = pickString(step, ['text', 'content', 'explanation', 'description', 'title']);
    return text ?? JSON.stringify(step);
  });
}

const QUESTION_TYPE_LABELS: Record<string, string> = {
  choice: '选择',
  fill: '填空',
  simple_calc: '简单计算',
  complex_calc: '综合计算',
  proof: '证明',
  essay: '论述',
};

export function questionTypeLabel(type: string): string {
  return QUESTION_TYPE_LABELS[type] ?? type;
}

const SCOPE_LABELS: Record<string, string> = {
  public: '公共题',
  space: '空间题',
  personal: '我的题',
};

export function scopeLabel(scope: string): string {
  return SCOPE_LABELS[scope] ?? scope;
}

export function gradeTone(grade: string): string {
  if (grade === 'A') return 'emerald';
  if (grade === 'B') return 'sky';
  return 'amber';
}

/** 难度是 0–1 的比例；没有值就返回 null（不假装有难度）。 */
export function difficultyMeta(difficulty: number | null): { label: string; tone: string } | null {
  if (difficulty === null || Number.isNaN(difficulty)) return null;
  if (difficulty < 0.4) return { label: '容易', tone: 'emerald' };
  if (difficulty < 0.7) return { label: '中等', tone: 'sky' };
  return { label: '较难', tone: 'amber' };
}

/** 题干可能是多行的 LaTeX/文本，只做空白修剪，不改写内容。 */
export function stemPreview(stem: string, maxLength = 120): string {
  const singleLine = stem.replace(/\s+/g, ' ').trim();
  if (singleLine.length <= maxLength) return singleLine;
  return `${singleLine.slice(0, maxLength)}…`;
}

/**
 * 后端时间戳是 ISO 字符串；这里固定成 ``YYYY-MM-DD HH:mm``（本地时区）。
 * 不用 ``toLocaleString``：不同浏览器 locale 输出不一致，页面对齐会抖。
 */
export function formatDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (part: number): string => String(part).padStart(2, '0');
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    ` ${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}