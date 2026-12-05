/**
 * assessment 模块的展示层工具：类型 / 状态文案、选项归一、时间与百分比。
 *
 * 只做防御式读取与翻译，不做业务计算：后端没给的值一律退化成「—」，避免出现
 * ``undefined`` / ``NaN`` / ``[object Object]``。
 */

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

// ------------------------------------------------------------------ 类型 / 状态

export interface KindMeta {
  label: string;
  short: string;
  tone: string;
  description: string;
}

const KIND_META: Record<string, KindMeta> = {
  capability: {
    label: '能力测评',
    short: '能力',
    tone: 'violet',
    description: '按学段/知识点抽 10 题，不限时，交卷后写入 E1 证据。',
  },
  mock_exam: {
    label: '模拟考试',
    short: '套卷',
    tone: 'sky',
    description: '按学段/学科抽 20 题，默认 90 分钟倒计时，交卷后写入 E4 证据。',
  },
};

export function kindMeta(kind: string | null | undefined): KindMeta {
  return KIND_META[kind ?? ''] ?? {
    label: kind || '未知类型',
    short: kind || '未知',
    tone: 'outline',
    description: '未知的测评类型。',
  };
}

export interface StatusMeta {
  label: string;
  tone: string;
  hint: string;
}

const STATUS_META: Record<string, StatusMeta> = {
  draft: { label: '未开始', tone: 'slate', hint: '创建后还没点「开始测评」' },
  active: { label: '进行中', tone: 'sky', hint: '已开始，作答中' },
  submitted: { label: '已交卷', tone: 'amber', hint: '已交卷，含待人工复核的主观题' },
  graded: { label: '已判分', tone: 'emerald', hint: '全部题目已判分' },
};

export function statusMeta(status: string | null | undefined): StatusMeta {
  return STATUS_META[status ?? ''] ?? {
    label: status || '未知状态',
    tone: 'outline',
    hint: '未知的测评状态。',
  };
}

export function isSubmittedStatus(status: string | null | undefined): boolean {
  return status === 'submitted' || status === 'graded';
}

// ------------------------------------------------------------------ 选项归一

export interface OptionView {
  key: string;
  text: string;
}

function readStringField(record: Record<string, unknown>, keys: readonly string[]): string | null {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === 'string' && value.trim() !== '') return value;
    if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  }
  return null;
}

/**
 * 把题目 ``options`` 归一成 ``[{key,text}]``。
 *
 * 后端允许三种形态（``questions`` 模块 options 是 JSONB）：
 * - ``["选项一", "选项二"]``                 → key 自动 A/B/C…
 * - ``[{"key":"A","text":"选项一"}, …]``     → 用自带 key/text
 * - ``{"A":"选项一","B":"选项二"}``          → 对象的键当 key
 */
export function readOptions(raw: unknown): OptionView[] {
  if (Array.isArray(raw)) {
    return raw.map((item, index) => {
      const fallbackKey = String.fromCharCode(65 + index);
      if (typeof item === 'string') return { key: fallbackKey, text: item };
      if (typeof item === 'number') return { key: fallbackKey, text: String(item) };
      if (isRecord(item)) {
        const key = readStringField(item, ['key', 'label', 'option', 'id']) ?? fallbackKey;
        const text =
          readStringField(item, ['text', 'content', 'value', 'label', 'name']) ?? '';
        return { key, text: text || key };
      }
      return { key: fallbackKey, text: String(item) };
    });
  }
  if (isRecord(raw)) {
    return Object.entries(raw).map(([key, value]) => {
      if (typeof value === 'string') return { key, text: value };
      if (typeof value === 'number' || typeof value === 'boolean') {
        return { key, text: String(value) };
      }
      const text = isRecord(value) ? readStringField(value, ['text', 'content', 'value', 'label']) : null;
      return { key, text: text ?? '' };
    });
  }
  return [];
}

/** 后端已保存的作答（任意 JSON）→ 输入框里的文本。 */
export function answerToText(raw: unknown): string {
  if (raw === null || raw === undefined) return '';
  if (typeof raw === 'string') return raw;
  if (typeof raw === 'number' || typeof raw === 'boolean') return String(raw);
  if (Array.isArray(raw)) {
    return raw
      .map((item) => (typeof item === 'string' ? item : JSON.stringify(item)))
      .join('、');
  }
  return JSON.stringify(raw);
}

// ------------------------------------------------------------------ 数值 / 时间

export function clampPercent(value: number | null | undefined): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  return Math.min(100, Math.max(0, value));
}

/** 0~1 的比率 → ``88%``；``null`` → ``—``（报告里正确率可能缺失）。 */
export function ratioText(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${Math.round(clampPercent(value <= 1 ? value * 100 : value))}%`;
}

/** 0~1 的分数 → 0~100 的条宽。 */
export function scorePercent(value: number | null | undefined): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  return clampPercent(value <= 1 ? value * 100 : value);
}

/** ``8`` / ``8.5`` 这类分值：整数不补小数点。 */
export function scoreText(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return Number.isInteger(value) ? String(value) : String(Math.round(value * 100) / 100);
}

/** 带符号的变化值，例如 ``+0.12`` / ``-0.05`` / ``—``。 */
export function deltaText(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const rounded = Math.round(value * 100) / 100;
  return `${rounded > 0 ? '+' : ''}${rounded}`;
}

/** ISO 时间 → ``2026-12-05 12:40``；无效值原样返回。 */
export function formatMoment(value: string | null | undefined): string {
  if (typeof value !== 'string' || value.trim() === '') return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** 秒 → ``12:34``（超过 1 小时 → ``1:02:03``）；非正值 → ``00:00``。 */
export function formatCountdown(totalSeconds: number): string {
  const safe = Number.isFinite(totalSeconds) ? Math.max(0, Math.floor(totalSeconds)) : 0;
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const seconds = safe % 60;
  const pad = (value: number): string => String(value).padStart(2, '0');
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${pad(minutes)}:${pad(seconds)}`;
}

/** 毫秒 → ``1 分 20 秒`` / ``45 秒``；用于答题用时展示。 */
export function formatDuration(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms <= 0) return '—';
  const totalSeconds = Math.round(ms / 1000);
  if (totalSeconds < 60) return `${totalSeconds} 秒`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return seconds === 0 ? `${minutes} 分` : `${minutes} 分 ${seconds} 秒`;
}

/**
 * 截止时间 → 剩余秒数（可为负）。
 *
 * 详情里的 ``deadline_at`` 只在 ``config.time_limit_minutes`` 生效时由 start 写入；
 * 缺失时返回 ``null``，表示不限时。
 */
export function remainingSeconds(deadlineAt: string | null | undefined, now: number): number | null {
  if (typeof deadlineAt !== 'string' || deadlineAt.trim() === '') return null;
  const deadline = new Date(deadlineAt).getTime();
  if (Number.isNaN(deadline)) return null;
  return Math.floor((deadline - now) / 1000);
}

/** 交卷前给用户看的一行摘要：已答 / 未答 / 总题数。 */
export function answeredSummary(answered: number, total: number): string {
  return `已答 ${answered} / ${total} 题，未答 ${Math.max(0, total - answered)} 题`;
}