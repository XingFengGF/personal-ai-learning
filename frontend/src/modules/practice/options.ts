/**
 * 选择题选项归一化（practice 模块私有）。
 *
 * 后端 ``Question.options`` 声明为 ``Any``（``backend/app/modules/questions/schemas.py``），
 * 实际形态随题库导入方式变化：
 *
 * - ``[{"key": "A", "text": "…"}, …]``（最常见）
 * - ``["选项一", "选项二"]``（纯字符串数组，键按 A/B/C 生成）
 * - ``{"A": "选项一", "B": "选项二"}``（键值对象）
 *
 * 统一收敛成 ``{key, label}``：**label 用来展示，点击提交的仍然是 key**。
 * 与 ``modules/questions/format.ts`` 的 ``normalizeOptions`` 语义一致，但这里刻意
 * 复制一份而不是跨模块 import——feature 模块之间不互相依赖（见 ``./api.ts`` 顶部约定）。
 */

export interface PracticeOption {
  /** 提交给后端的选项键，例如 ``A``。 */
  key: string;
  /** 展示给用户的选项文本；后端没给文本时退化成键本身。 */
  label: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function pickString(record: Record<string, unknown>, keys: readonly string[]): string | null {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === 'string' && value.trim()) return value;
    if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  }
  return null;
}

function renderScalar(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (value === null || value === undefined) return '';
  if (isRecord(value)) {
    const text = pickString(value, ['text', 'label', 'content', 'value']);
    if (text) return text;
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/**
 * 把 ``options``（数组 / 对象 / 标量）统一成 ``{key,label}[]``。
 *
 * 无法识别时返回空数组：宁可让用户手填，也不渲染一堆 ``[object Object]`` 按钮。
 */
export function normalizePracticeOptions(raw: unknown): PracticeOption[] {
  if (raw === null || raw === undefined) return [];

  if (Array.isArray(raw)) {
    const options: PracticeOption[] = [];
    raw.forEach((item, index) => {
      const fallbackKey = String.fromCharCode(65 + index);
      if (isRecord(item)) {
        const key = pickString(item, ['key', 'id', 'option', 'code']) ?? fallbackKey;
        // 只认常见文本字段：认不出就退化成「只显示字母」，不要渲染对象 JSON。
        const label = pickString(item, ['text', 'label', 'content', 'value', 'title', 'body']);
        options.push({ key, label: label?.trim() ? label : key });
        return;
      }
      const label = renderScalar(item);
      options.push({ key: fallbackKey, label: label.trim() ? label : fallbackKey });
    });
    return options;
  }

  if (isRecord(raw)) {
    return Object.entries(raw).map(([key, value]) => {
      const label = renderScalar(value);
      return { key, label: label.trim() ? label : key };
    });
  }

  // 标量（例如只有一个选项的题干）：给一个 A 键，文本就是它自己。
  const label = renderScalar(raw);
  return label.trim() ? [{ key: 'A', label }] : [];
}