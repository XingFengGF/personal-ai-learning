/**
 * settings 模块 · 空间策略的纯函数层：JSON 取值、表单草稿、补丁构造与本地校验。
 *
 * 设计原则：
 *
 * - **只校验"用户改动的字段"**。后端 ``config_schema.py`` 的 choices 与预设
 *   （``kernel/config/defaults.json`` 的 profile 段）可能不一致，若对"当前生效值"
 *   也做白名单校验，会出现"什么都没改却一直报错"的死状态。因此这里逐字段比较
 *   draft 与生效值：相同则不进补丁、不校验；不同才校验并进补丁。
 * - **补丁只带改动的键**。后端 ``config_service._apply`` 把 ``value`` 与当前生效值
 *   ``deep_merge`` 后再校验，所以部分发布是官方支持的用法，也能避免把整段（含
 *   ``aqse.task_profiles`` 这种大对象）回传覆盖掉。
 * - 本地能算的上下界与后端 ``SECTION_SCHEMAS`` 对齐，减少必 422 的请求；后端仍是
 *   最终裁判，422 的 ``details.fields/errors`` 由 ``readConfigIssues`` 展示。
 */

export type JsonRecord = Record<string, unknown>;

/** ``{patch, problems}``：``problems`` 非空时不要发请求。 */
export interface PolicyPatch {
  patch: JsonRecord;
  problems: string[];
}

// ------------------------------------------------------------------ 取值助手

export function asRecord(value: unknown): JsonRecord | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as JsonRecord)
    : null;
}

export function readString(record: JsonRecord, key: string): string | null {
  const value = record[key];
  return typeof value === 'string' && value.trim() ? value : null;
}

export function readInt(record: JsonRecord, key: string): number | null {
  const value = record[key];
  return typeof value === 'number' && Number.isInteger(value) ? value : null;
}

export function readBool(record: JsonRecord, key: string): boolean | null {
  const value = record[key];
  return typeof value === 'boolean' ? value : null;
}

export function readNumberList(record: JsonRecord, key: string): number[] | null {
  const value = record[key];
  if (!Array.isArray(value)) return null;
  const numbers = value.filter(
    (item): item is number => typeof item === 'number' && Number.isFinite(item),
  );
  return numbers.length === value.length ? numbers : null;
}

function draftNumber(value: number | null): string {
  return value === null ? '' : String(value);
}

// -------------------------------------------------------------------- tutor

/** ``tutor.policy``：后端 ``tutor/contracts.py`` 的 ``Policy`` 枚举。 */
export const TUTOR_POLICIES = ['capped_L1', 'adaptive_L0L3'] as const;
export type TutorPolicy = (typeof TUTOR_POLICIES)[number];

/** ``tutor.solution_view``：后端 ``tutor/contracts.py`` 的 ``SolutionView`` 枚举。 */
export const SOLUTION_VIEWS = ['on_request', 'after_attempt', 'after_hint_ladder'] as const;
export type SolutionView = (typeof SOLUTION_VIEWS)[number];

/** ``tutor.max_hint_level`` 的合法取值（后端起止 0~4）。 */
export const HINT_LEVELS = [0, 1, 2, 3, 4] as const;

export const TUTOR_POLICY_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'capped_L1', label: 'capped_L1 · 封顶只到 L1 提示' },
  { value: 'adaptive_L0L3', label: 'adaptive_L0L3 · 按表现自适应 L0–L3' },
];

export const SOLUTION_VIEW_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'on_request', label: 'on_request · 学生主动要求才展示解析' },
  { value: 'after_attempt', label: 'after_attempt · 作答之后才可看解析' },
  { value: 'after_hint_ladder', label: 'after_hint_ladder · 走完提示阶梯后才可看' },
];

export interface TutorDraft {
  maxHintLevel: string;
  policy: string;
  solutionView: string;
}

export function tutorDraft(value: JsonRecord): TutorDraft {
  return {
    maxHintLevel: draftNumber(readInt(value, 'max_hint_level') ?? 2),
    policy: readString(value, 'policy') ?? 'adaptive_L0L3',
    solutionView: readString(value, 'solution_view') ?? 'after_attempt',
  };
}

function isOneOf<T extends string>(options: readonly T[], value: string): value is T {
  return (options as readonly string[]).includes(value);
}

export function tutorPatch(draft: TutorDraft, current: JsonRecord): PolicyPatch {
  const patch: JsonRecord = {};
  const problems: string[] = [];

  const currentLevel = readInt(current, 'max_hint_level');
  const level = Number(draft.maxHintLevel);
  if (draft.maxHintLevel.trim() === '') {
    problems.push('max_hint_level 不能留空。');
  } else if (!Number.isInteger(level) || level < 0 || level > 4) {
    problems.push('max_hint_level 必须是 0~4 的整数。');
  } else if (level !== currentLevel) {
    patch['max_hint_level'] = level;
  }

  const currentPolicy = readString(current, 'policy');
  if (draft.policy !== currentPolicy) {
    if (!isOneOf(TUTOR_POLICIES, draft.policy)) {
      problems.push('policy 只能是 capped_L1 / adaptive_L0L3。');
    } else {
      patch['policy'] = draft.policy;
    }
  }

  const currentView = readString(current, 'solution_view');
  if (draft.solutionView !== currentView) {
    if (!isOneOf(SOLUTION_VIEWS, draft.solutionView)) {
      problems.push('solution_view 只能是 on_request / after_attempt / after_hint_ladder。');
    } else {
      patch['solution_view'] = draft.solutionView;
    }
  }

  return { patch, problems };
}

// --------------------------------------------------------------------- aqse

export interface AqseDraft {
  low: string;
  high: string;
  cooldownDays: string;
}

export function aqseDraft(value: JsonRecord): AqseDraft {
  const range = readNumberList(value, 'difficulty_range');
  return {
    low: range && range.length >= 2 ? String(range[0] ?? '') : '0.2',
    high: range && range.length >= 2 ? String(range[1] ?? '') : '0.7',
    cooldownDays: draftNumber(readInt(value, 'cooldown_days') ?? 0),
  };
}

export function aqsePatch(draft: AqseDraft, current: JsonRecord): PolicyPatch {
  const patch: JsonRecord = {};
  const problems: string[] = [];

  const currentRange = readNumberList(current, 'difficulty_range') ?? [];
  const low = Number(draft.low);
  const high = Number(draft.high);
  const changed = low !== currentRange[0] || high !== currentRange[1];
  if (draft.low.trim() === '' || draft.high.trim() === '') {
    problems.push('difficulty_range 的下界与上界都要填写。');
  } else if (!Number.isFinite(low) || !Number.isFinite(high)) {
    problems.push('difficulty_range 的上下界必须是数值。');
  } else if (low < 0 || low > 1 || high < 0 || high > 1) {
    problems.push('difficulty_range 的两个值都必须在 0~1 之间。');
  } else if (low > high) {
    problems.push('difficulty_range 的下界不能大于上界。');
  } else if (changed) {
    patch['difficulty_range'] = [low, high];
  }

  const currentCooldown = readInt(current, 'cooldown_days');
  const cooldownRaw = draft.cooldownDays.trim();
  if (cooldownRaw === '') {
    if (currentCooldown !== null) problems.push('cooldown_days 不能留空。');
  } else {
    const cooldown = Number(cooldownRaw);
    if (!Number.isInteger(cooldown) || cooldown < 0 || cooldown > 365) {
      problems.push('cooldown_days 必须是 0~365 的整数。');
    } else if (cooldown !== currentCooldown) {
      patch['cooldown_days'] = cooldown;
    }
  }

  return { patch, problems };
}

// ----------------------------------------------------------------- capacity

/**
 * 每日容量四项。
 *
 * ``daily_new_max`` / ``daily_review_max`` / ``daily_other_max`` 的上下界取自
 * ``config_schema.SECTION_SCHEMAS['capacity']``；``daily_minutes`` 后端 schema
 * **没有**声明（只校验已声明字段，未知键原样落库），因此这里用 0~1440 作为界面约束，
 * 真正的时长下限仍由 ``load.min_daily_minutes`` 控制。
 */
export const CAPACITY_FIELDS = [
  {
    key: 'daily_new_max',
    draft: 'dailyNewMax',
    label: 'daily_new_max',
    hint: '每日新学题上限（0~500）',
    min: 0,
    max: 500,
    placeholder: '15',
  },
  {
    key: 'daily_review_max',
    draft: 'dailyReviewMax',
    label: 'daily_review_max',
    hint: '每日复习题上限（0~2000）',
    min: 0,
    max: 2000,
    placeholder: '40',
  },
  {
    key: 'daily_other_max',
    draft: 'dailyOtherMax',
    label: 'daily_other_max',
    hint: '每日其它任务上限（0~500）',
    min: 0,
    max: 500,
    placeholder: '10',
  },
  {
    key: 'daily_minutes',
    draft: 'dailyMinutes',
    label: 'daily_minutes',
    hint: '每日学习时长（分钟，0~1440）',
    min: 0,
    max: 1440,
    placeholder: '60',
  },
] as const;

export interface CapacityDraft {
  dailyNewMax: string;
  dailyReviewMax: string;
  dailyOtherMax: string;
  dailyMinutes: string;
}

export function capacityDraft(value: JsonRecord): CapacityDraft {
  return {
    dailyNewMax: draftNumber(readInt(value, 'daily_new_max')),
    dailyReviewMax: draftNumber(readInt(value, 'daily_review_max')),
    dailyOtherMax: draftNumber(readInt(value, 'daily_other_max')),
    dailyMinutes: draftNumber(readInt(value, 'daily_minutes')),
  };
}

export function capacityPatch(draft: CapacityDraft, current: JsonRecord): PolicyPatch {
  const patch: JsonRecord = {};
  const problems: string[] = [];

  for (const field of CAPACITY_FIELDS) {
    const raw = draft[field.draft].trim();
    const currentValue = readInt(current, field.key);
    if (raw === '') {
      if (currentValue !== null) problems.push(`${field.label} 不能留空。`);
      continue;
    }
    const value = Number(raw);
    if (!Number.isInteger(value)) {
      problems.push(`${field.label} 必须是整数。`);
      continue;
    }
    if (value < field.min || value > field.max) {
      problems.push(`${field.label} 必须在 ${field.min}~${field.max} 之间。`);
      continue;
    }
    if (value !== currentValue) patch[field.key] = value;
  }

  return { patch, problems };
}

// ----------------------------------------------------------- external_egress

export interface EgressDraft {
  denyByDefault: boolean;
}

export function egressDraft(value: JsonRecord): EgressDraft {
  return { denyByDefault: readBool(value, 'deny_by_default') ?? true };
}

export function egressPatch(draft: EgressDraft, current: JsonRecord): PolicyPatch {
  // 未声明时按后端默认语义（拒绝）当作基线，避免"打开页面就算已改动"。
  const baseline = readBool(current, 'deny_by_default') ?? true;
  const patch: JsonRecord = {};
  if (draft.denyByDefault !== baseline) {
    patch['deny_by_default'] = draft.denyByDefault;
  }
  return { patch, problems: [] };
}

// ------------------------------------------------------------------- 展示

const pad = (value: number): string => String(value).padStart(2, '0');

/** ISO 时间 → 本地 ``YYYY-MM-DD HH:mm``；无法解析时原样返回。 */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** 只读 JSON 展示：``JSON.stringify`` 失败时退化为 ``String``，永不抛。 */
export function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? '（空）';
  } catch {
    return String(value);
  }
}