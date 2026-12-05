/**
 * 展示层工具：状态/类型文案、时间格式化、进度百分比、错误文案、证据解析。
 *
 * 只做「翻译 + 格式化」，不做业务计算；后端枚举升级时未知值原样回显，
 * 不让前端因为一个没见过的状态白屏。
 */
import { ApiError } from '../../kernel/api/client';

// ------------------------------------------------------------------ 项目状态
const PROJECT_STATUSES: Record<string, { label: string; tone: string; hint: string }> = {
  active: { label: '进行中', tone: 'emerald', hint: '还在推进中' },
  completed: { label: '已完成', tone: 'sky', hint: '已交付，可重新打开' },
  archived: { label: '已归档', tone: 'outline', hint: '终态，不再变更' },
};

export function projectStatusMeta(status: string): { label: string; tone: string; hint: string } {
  return (
    PROJECT_STATUSES[status] ?? {
      label: status || '未知状态',
      tone: 'slate',
      hint: '后端返回了前端未登记的状态',
    }
  );
}

/** 列表筛选下拉：与后端 ``PROJECT_STATUSES`` 一致。 */
export const PROJECT_STATUS_OPTIONS = [
  { value: '', label: '全部状态' },
  { value: 'active', label: '进行中' },
  { value: 'completed', label: '已完成' },
  { value: 'archived', label: '已归档' },
] as const;

// ------------------------------------------------------------------ 项目类型
const PROJECT_TYPES: Record<string, { label: string; tone: string }> = {
  course_project: { label: '课程项目', tone: 'violet' },
  practice: { label: '实践项目', tone: 'emerald' },
  competition: { label: '竞赛项目', tone: 'amber' },
  open_source: { label: '开源项目', tone: 'sky' },
  research: { label: '研究项目', tone: 'slate' },
  other: { label: '其他', tone: 'outline' },
};

export function projectTypeMeta(type: string): { label: string; tone: string } {
  return PROJECT_TYPES[type] ?? { label: type || '未分类', tone: 'outline' };
}

/**
 * 「新建项目」下拉。取值与后端 ``models.PROJECT_TYPES`` 一致——project_type
 * 在 API 层是开放枚举（只限长度 48），但前端只给这六个稳定选项，避免脏数据。
 */
export const PROJECT_TYPE_OPTIONS = [
  { value: 'course_project', label: '课程项目' },
  { value: 'practice', label: '实践项目' },
  { value: 'competition', label: '竞赛项目' },
  { value: 'open_source', label: '开源项目' },
  { value: 'research', label: '研究项目' },
  { value: 'other', label: '其他' },
] as const;

/** 列表筛选下拉（比新建多一个「全部类型」）。 */
export const PROJECT_TYPE_FILTER_OPTIONS = [
  { value: '', label: '全部类型' },
  ...PROJECT_TYPE_OPTIONS,
] as const;

// ---------------------------------------------------------------- 里程碑状态
const MILESTONE_STATUSES: Record<string, { label: string; tone: string }> = {
  pending: { label: '待完成', tone: 'outline' },
  completed: { label: '已完成', tone: 'emerald' },
};

export function milestoneStatusMeta(status: string): { label: string; tone: string } {
  return (
    MILESTONE_STATUSES[status] ?? { label: status || '未知状态', tone: 'slate' }
  );
}

// ------------------------------------------------------------------ 时间格式
function pad(value: number): string {
  return String(value).padStart(2, '0');
}

const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/** 纯日期按**本地**零点解析，避免 ``new Date('2026-12-05')`` 的 UTC 偏移差一天。 */
function parseDate(value: string): Date | null {
  const match = DATE_ONLY_RE.exec(value.trim());
  if (match) {
    return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** ISO → 「YYYY-MM-DD」；空值显示「—」，无效值原样返回。 */
export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const date = parseDate(value);
  if (date === null) return value;
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** ISO → 「MM-DD HH:mm」；空值显示「—」。 */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** 本地今天 ``YYYY-MM-DD``，用于日期输入框默认值。 */
export function todayDateInput(): string {
  const now = new Date();
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** ``<input type="date">`` 的值 → ISO（本地零点）；空串返回 ``null``。 */
export function dateInputToIso(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const date = parseDate(trimmed);
  return date === null ? null : date.toISOString();
}

/** ISO → ``<input type="date">`` 的值；解析失败返回空串。 */
export function isoToDateInput(value: string | null | undefined): string {
  if (!value) return '';
  const date = parseDate(value);
  if (date === null) return '';
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

// ------------------------------------------------------------------ 进度计算
/** 0～1 的比率，越界与 NaN 一律夹到 [0, 1]。 */
export function clampRatio(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}

/** 0～1 → 「42%」。 */
export function formatPercent(ratio: number): string {
  return `${Math.round(clampRatio(ratio) * 100)}%`;
}

/** 「完成数 / 总数」。 */
export function formatCounts(completed: number, total: number): string {
  return `${completed} / ${total}`;
}

// --------------------------------------------------------------- github_url
/**
 * 与后端 ``schemas._check_url`` 保持一致的前端校验：
 * 允许 http(s) / ``git@`` / ``ssh://``，最长 500 字符。
 *
 * 返回错误文案，合法时返回 ``null``（只拦明显写错的输入，避免无谓的 422 往返）。
 */
export function githubUrlError(value: string): string | null {
  const text = value.trim();
  if (!text) return null;
  if (text.length > 500) return '仓库地址最长 500 字符';
  if (!/^(https?:\/\/|git@|ssh:\/\/)/.test(text)) {
    return '仓库地址必须以 http://、https://、git@ 或 ssh:// 开头';
  }
  return null;
}

// ------------------------------------------------------------------ 证据解析
export interface EvidenceInfo {
  /** 完成说明（后端把 ``note`` 存在 ``evidence.note``）。 */
  note: string | null;
  /** kernel 的 E6 权重：客观判分 0.85 / 主观自评 0.60。 */
  weight: number | null;
  objective: boolean | null;
  /** 客观判分记录（沙箱用例、提交哈希等），后端原样存 JSONB。 */
  stepRecords: Record<string, unknown>;
  /** 调用方额外塞进 ``evidence`` 的内容（后端放在 ``extra``）。 */
  extra: Record<string, unknown>;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** 宽容解析里程碑的 ``evidence`` JSONB（字段缺失/类型不对都不抛错）。 */
export function readEvidence(evidence: Record<string, unknown>): EvidenceInfo {
  const rawNote = evidence['note'];
  const rawWeight = evidence['evidence_weight'];
  const rawObjective = evidence['objective'];
  return {
    note: typeof rawNote === 'string' && rawNote.trim() ? rawNote.trim() : null,
    weight:
      typeof rawWeight === 'number' && Number.isFinite(rawWeight) ? rawWeight : null,
    objective: typeof rawObjective === 'boolean' ? rawObjective : null,
    stepRecords: asRecord(evidence['step_records']) ?? {},
    extra: asRecord(evidence['extra']) ?? {},
  };
}

/** ``evidence_counts`` → 「E6 × 2」；空对象显示「暂无 E6 证据」。 */
export function evidenceCountsLabel(counts: Record<string, number>): string {
  const entries = Object.entries(counts).filter(([, count]) => count > 0);
  if (entries.length === 0) return '暂无 E6 证据';
  return entries.map(([type, count]) => `${type} × ${count}`).join(' · ');
}

/** ``step_records`` 里挑几个常用键做一行摘要（不可读时返回空串）。 */
export function stepRecordsLabel(records: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const [key, value] of Object.entries(records)) {
    if (value === null || value === undefined) continue;
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      parts.push(`${key}=${String(value)}`);
    }
    if (parts.length >= 4) break;
  }
  return parts.join(' · ');
}

// ------------------------------------------------------------------ 错误文案
/**
 * toast 文案 —— **总是**把后端 ``code`` 露出来，便于对着日志排障。
 *
 * 例：``HTTP 409 · invalid_status_transition · 项目状态不能从 'archived' 迁移到 ...``；
 * 422 额外拼上 ``details.errors[]`` 摊平后的字段明细。
 */
export function describeError(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    const head = error.status > 0 ? `HTTP ${error.status} · ${error.code}` : error.code;
    const detail = error.detailMessage;
    return `${head} · ${error.message}${detail ? `：${detail}` : ''}`;
  }
  if (error instanceof Error && error.message) return `${fallback}：${error.message}`;
  return fallback;
}