/**
 * 展示层工具：文案映射、时间格式化、错误文案、考试条目宽容解析。
 *
 * 只做「翻译 + 格式化」，不做业务计算；所有阈值与状态都以后端返回的枚举为准，
 * 遇到未知值原样回显（后端升级不该让前端白屏）。
 */
import { ApiError } from '../../kernel/api/client';
import type { Task, ExamItem } from './types';

// ---------------------------------------------------------------------- 目标
const GOAL_TYPES: Record<string, { label: string; tone: string }> = {
  long: { label: '长期', tone: 'violet' },
  stage: { label: '阶段', tone: 'sky' },
  short: { label: '短期', tone: 'emerald' },
};

export function goalTypeMeta(type: string): { label: string; tone: string } {
  return GOAL_TYPES[type] ?? { label: type || '未知类型', tone: 'slate' };
}

/** 用于「新建目标」下拉：顺序与后端枚举一致（long → stage → short）。 */
export const GOAL_TYPE_OPTIONS = [
  { value: 'long', label: '长期目标' },
  { value: 'stage', label: '阶段目标' },
  { value: 'short', label: '短期目标' },
] as const;

const GOAL_STATUSES: Record<string, { label: string; tone: string }> = {
  active: { label: '进行中', tone: 'emerald' },
  achieved: { label: '已达成', tone: 'sky' },
  archived: { label: '已归档', tone: 'outline' },
};

export function goalStatusMeta(status: string): { label: string; tone: string } {
  return GOAL_STATUSES[status] ?? { label: status || '未知状态', tone: 'slate' };
}

// ---------------------------------------------------------------------- 计划
const PLAN_STATUSES: Record<string, { label: string; tone: string }> = {
  active: { label: '进行中', tone: 'emerald' },
  completed: { label: '已完成', tone: 'sky' },
  archived: { label: '已归档', tone: 'outline' },
};

export function planStatusMeta(status: string): { label: string; tone: string } {
  return PLAN_STATUSES[status] ?? { label: status || '未知状态', tone: 'slate' };
}

// ---------------------------------------------------------------------- 任务
const TASK_TYPES: Record<string, { label: string; tone: string }> = {
  new: { label: '新学', tone: 'violet' },
  review: { label: '复习', tone: 'sky' },
  ability: { label: '能力训练', tone: 'emerald' },
  exam_prep: { label: '备考', tone: 'amber' },
  retest: { label: '复测', tone: 'amber' },
  other: { label: '其他', tone: 'slate' },
};

export function taskTypeMeta(type: string): { label: string; tone: string } {
  return TASK_TYPES[type] ?? { label: type || '任务', tone: 'slate' };
}

/** 「新建任务」下拉：与后端 ``TASK_TYPES`` 一致。 */
export const TASK_TYPE_OPTIONS = [
  { value: 'new', label: '新学' },
  { value: 'review', label: '复习' },
  { value: 'ability', label: '能力训练' },
  { value: 'exam_prep', label: '备考' },
  { value: 'retest', label: '复测' },
  { value: 'other', label: '其他' },
] as const;

const TASK_STATUSES: Record<string, { label: string; tone: string }> = {
  pending: { label: '待开始', tone: 'outline' },
  in_progress: { label: '进行中', tone: 'sky' },
  done: { label: '已完成', tone: 'emerald' },
  postponed: { label: '已顺延', tone: 'amber' },
  cancelled: { label: '已取消', tone: 'slate' },
};

export function taskStatusMeta(status: string): { label: string; tone: string } {
  return TASK_STATUSES[status] ?? { label: status || '未知状态', tone: 'slate' };
}

export const TASK_STATUS_OPTIONS = [
  { value: 'pending', label: '待开始' },
  { value: 'in_progress', label: '进行中' },
  { value: 'done', label: '已完成' },
  { value: 'postponed', label: '已顺延' },
  { value: 'cancelled', label: '已取消' },
] as const;

/** 「编辑任务」下拉（TaskPatch 支持 status，但不能改 task_type）。 */
export const TASK_EDIT_STATUS_OPTIONS = TASK_STATUS_OPTIONS;

/** 顺延原因：后端 ``reason`` 是自由字符串，这里给一组稳定值便于统计。 */
export const POSTPONE_REASONS = [
  { value: 'user', label: '我主动顺延' },
  { value: 'capacity', label: '今天容量不足' },
  { value: 'illness', label: '身体不适' },
  { value: 'other', label: '其他原因' },
] as const;

export function postponeReasonLabel(reason: string | null): string {
  if (!reason) return '';
  const found = POSTPONE_REASONS.find((item) => item.value === reason);
  return found ? found.label : reason;
}

/** 优先级 1（最高）～5（最低）。 */
export function priorityMeta(priority: number): { label: string; tone: string } {
  if (priority <= 2) return { label: `P${priority} 高`, tone: 'amber' };
  if (priority === 3) return { label: 'P3 中', tone: 'slate' };
  return { label: `P${priority} 低`, tone: 'outline' };
}

/** 任务是否还能被操作（未完成 / 未取消）。 */
export function isTaskOpen(task: Task): boolean {
  return task.status !== 'done' && task.status !== 'cancelled';
}

export interface PostponeInfo {
  count: number;
  reason: string | null;
  branch: string | null;
  deferredBy: string | null;
}

/** 从 payload 读顺延信息（后端把 count/reason/branch 放在 payload 里）。 */
export function readPostponeInfo(payload: Record<string, unknown>): PostponeInfo {
  const rawCount = payload['postponed_count'];
  const count = typeof rawCount === 'number' && rawCount > 0 ? Math.trunc(rawCount) : 0;
  return {
    count,
    reason: readText(payload, ['postponed_reason']),
    branch: readText(payload, ['postponed_branch']),
    deferredBy: readText(payload, ['deferred_by']),
  };
}

// ------------------------------------------------------------------ 时间格式
function pad(value: number): string {
  return String(value).padStart(2, '0');
}

const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * 解析后端日期。
 *
 * 纯日期（``YYYY-MM-DD``，如 ``goals.target_date`` / ``exams.exam_date``）按**本地**
 * 零点解析：直接 ``new Date('2026-12-05')`` 会得到 UTC 零点，在负时区会整体差一天。
 * 其余（带时区的 ISO 时间）交给 ``Date`` 自己处理。
 */
function parseLocalDate(value: string): Date | null {
  const match = DATE_ONLY_RE.exec(value.trim());
  if (match) {
    return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** ISO → 「MM-DD HH:mm」；无值显示「不限时」。无效值原样返回。 */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '不限时';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** ISO / ``YYYY-MM-DD`` → 「YYYY-MM-DD」；无值显示「—」。 */
export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const date = parseLocalDate(value);
  if (date === null) return value;
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** 时间范围「起 → 止」，两端都可空。 */
export function formatDateRange(start: string | null, end: string | null): string {
  if (!start && !end) return '未设置起止';
  return `${start ? formatDate(start) : '不限'} → ${end ? formatDate(end) : '不限'}`;
}

/** ISO → ``datetime-local`` 输入框的值（本地时区）。 */
export function toDateTimeLocal(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** ``datetime-local`` 值（本地时区）→ ISO；空串返回 null。 */
export function fromDateTimeLocal(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const date = new Date(trimmed);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString();
}

/** 日期输入框默认值：本地今天 ``YYYY-MM-DD``。 */
export function todayDateInput(): string {
  const now = new Date();
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/**
 * 「今天 23:59」的 ``datetime-local`` 值。
 *
 * 新建任务的默认截止时间：``GET /planning/tasks/today`` 只返回 ``due_at`` 落在
 * 今天 [00:00, 24:00) 的任务，所以不定时的任务不会出现在今日列表里。
 */
export function todayEndLocal(): string {
  return `${todayDateInput()}T23:59`;
}

/** 距目标日期的自然日差（本地日历日，今天=0，过去为负）。无效值返回 null。 */
export function daysUntil(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const target = parseLocalDate(iso);
  if (target === null) return null;
  const now = new Date();
  const targetDay = new Date(target.getFullYear(), target.getMonth(), target.getDate());
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((targetDay.getTime() - today.getTime()) / 86_400_000);
}

/** 倒计时文案。 */
export function countdownLabel(days: number | null): string {
  if (days === null) return '日期待定';
  if (days === 0) return '就在今天';
  if (days === 1) return '明天';
  if (days > 1) return `${days} 天后`;
  return `已过 ${Math.abs(days)} 天`;
}

export function countdownTone(days: number | null): string {
  if (days === null) return 'outline';
  if (days < 0) return 'outline';
  if (days <= 3) return 'amber';
  if (days <= 14) return 'sky';
  return 'emerald';
}

/** 百分比（0～1 的分数 → 「42%」）。 */
export function percentOf(part: number, total: number): string {
  if (!Number.isFinite(total) || total <= 0) return '0%';
  const ratio = Math.max(0, Math.min(1, part / total));
  return `${Math.round(ratio * 100)}%`;
}

export function clampRatio(part: number, total: number): number {
  if (!Number.isFinite(total) || total <= 0) return 0;
  return Math.max(0, Math.min(1, part / total));
}

// ------------------------------------------------------------------ 错误文案
/**
 * toast 文案 —— **总是**把后端 ``code`` 露出来，便于直接对着日志排障。
 *
 * 例：``HTTP 409 · task_completed · 任务已完成，不能重复完成``；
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

/** 404 / 405 / 501 = 该接口在当前后端上不存在（未部署或未挂载）。 */
export function isEndpointMissing(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.status === 404 || error.status === 405 || error.status === 501)
  );
}

// -------------------------------------------------------------- 考试宽容解析
function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

export function readText(source: Record<string, unknown>, keys: readonly string[]): string | null {
  for (const key of keys) {
    const value = source[key];
    if (typeof value === 'string' && value.trim()) return value.trim();
    if (typeof value === 'number') return String(value);
  }
  return null;
}

interface NormalizedExamDate {
  value: string;
  hasTime: boolean;
}

function normalizeExamDate(raw: string): NormalizedExamDate | null {
  const trimmed = raw.trim();
  if (DATE_ONLY_RE.test(trimmed)) {
    return { value: trimmed, hasTime: false };
  }
  const date = new Date(trimmed);
  if (Number.isNaN(date.getTime())) return null;
  return { value: date.toISOString(), hasTime: true };
}

function examTimestamp(exam: ExamItem): number {
  const date = new Date(exam.exam_at);
  return Number.isNaN(date.getTime()) ? Number.POSITIVE_INFINITY : date.getTime();
}

/**
 * 把 ``GET /planning/exams`` 的响应归一化成 ``ExamItem[]``。
 *
 * 后端契约是 ``ExamOut``（``id / subject / exam_date / note``，``exam_date`` 为纯日期），
 * 这里同时兼容旧版/变体字段名（``title/name``、``exam_at``），解析不出来的条目直接丢弃，
 * 绝不因为一条脏数据把整页打挂。
 */
export function parseExams(raw: unknown): ExamItem[] {
  const list = Array.isArray(raw) ? raw : asRecord(raw)?.['items'];
  if (!Array.isArray(list)) return [];

  const exams: ExamItem[] = [];
  list.forEach((entry, index) => {
    const record = asRecord(entry);
    if (!record) return;
    // 后端的「考试名」是 subject；老数据/兼容字段可能是 title / name。
    const title = readText(record, ['subject', 'title', 'name', 'exam_name']);
    const rawDate = readText(record, ['exam_date', 'exam_at', 'date', 'at', 'start_at', 'starts_at']);
    if (!title || !rawDate) return;
    const normalized = normalizeExamDate(rawDate);
    if (!normalized) return;
    const id =
      readText(record, ['id', 'exam_id', 'uuid']) ?? `exam-${index}-${normalized.value}`;
    exams.push({
      id,
      title,
      exam_at: normalized.value,
      has_time: normalized.hasTime,
      subject: readText(record, ['subject']),
      note: readText(record, ['note', 'notes', 'description', '备注']),
    });
  });

  return exams.sort((left, right) => examTimestamp(left) - examTimestamp(right));
}

/** 考试时间展示：只有日期时显示日期，带时刻时显示「日期 时:分」。 */
export function formatExamWhen(exam: ExamItem): string {
  return exam.has_time ? formatDateTime(exam.exam_at) : formatDate(exam.exam_at);
}