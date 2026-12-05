/** library 模块的展示辅助：状态文案、时间/体积格式化、任务结果摘要。 */
import type { ParseTaskOut } from './api';

/** 全局 ``.badge--*`` 色调（见 src/index.css）。 */
export type BadgeTone = 'slate' | 'amber' | 'sky' | 'emerald' | 'violet' | 'outline';

export interface StatusMeta {
  label: string;
  tone: BadgeTone;
}

const DOCUMENT_STATUS: Record<string, StatusMeta> = {
  pending: { label: '待解析', tone: 'amber' },
  parsing: { label: '解析中', tone: 'sky' },
  parsed: { label: '已解析', tone: 'emerald' },
  failed: { label: '解析失败', tone: 'amber' },
};

/** 文档状态 → 文案/色调；未知状态原样显示，不猜。 */
export function documentStatusMeta(status: string): StatusMeta {
  return DOCUMENT_STATUS[status] ?? { label: status || '未知', tone: 'slate' };
}

const TASK_STATUS: Record<string, StatusMeta> = {
  queued: { label: '排队中', tone: 'slate' },
  submitted: { label: '已提交', tone: 'sky' },
  polling: { label: '解析中', tone: 'sky' },
  succeeded: { label: '已完成', tone: 'emerald' },
  failed: { label: '失败', tone: 'amber' },
  cancelled: { label: '已取消', tone: 'slate' },
};

/** 解析任务状态 → 文案/色调。 */
export function taskStatusMeta(status: string | undefined): StatusMeta {
  if (!status) return { label: '等待中', tone: 'slate' };
  return TASK_STATUS[status] ?? { label: status, tone: 'slate' };
}

/** 终态：轮询到此停止（与后端 ``TERMINAL_TASK_STATUSES`` 对齐）。 */
export function isTerminalTaskStatus(status: string | undefined): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled';
}

/** 活跃态：需要继续 2s 轮询。 */
export function isActiveTaskStatus(status: string | undefined): boolean {
  return status === 'queued' || status === 'submitted' || status === 'polling';
}

const ROUTE_LABELS: Record<string, string> = {
  keyword: '关键词',
  vector: '向量',
  metadata: '元数据',
  hybrid: '混合',
};

export function routeLabel(route: string): string {
  return ROUTE_LABELS[route] ?? (route || '未知');
}

export function routeTone(route: string): BadgeTone {
  if (route === 'vector') return 'violet';
  if (route === 'metadata') return 'sky';
  if (route === 'hybrid') return 'emerald';
  return 'outline';
}

/** ``1234`` → ``1.2 KB``；0 值也给出可读结果。 */
export function formatBytes(bytes: number | null | undefined): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB'];
  let value = bytes / 1024;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[unitIndex] ?? 'B'}`;
}

/** ISO 时间 → 本地 ``YYYY-MM-DD HH:mm:ss``；无法解析时原样返回。 */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (part: number): string => String(part).padStart(2, '0');
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  );
}

/** 检索结果的内容摘要：压平空白后截断，避免整页被长文本撑爆。 */
export function previewText(value: string, max = 280): string {
  const flattened = value.replace(/\s+/g, ' ').trim();
  if (flattened.length <= max) return flattened;
  return `${flattened.slice(0, max)}…`;
}

export function shortId(id: string | null | undefined): string {
  if (!id) return '—';
  return id.length > 8 ? id.slice(0, 8) : id;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

export function readNumber(record: Record<string, unknown> | null | undefined, key: string): number | null {
  const value = record?.[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function readString(record: Record<string, unknown> | null | undefined, key: string): string | null {
  const value = record?.[key];
  return typeof value === 'string' && value.trim() ? value : null;
}

export function readBoolean(
  record: Record<string, unknown> | null | undefined,
  key: string,
): boolean | null {
  const value = record?.[key];
  return typeof value === 'boolean' ? value : null;
}

export interface ParseResultSummary {
  chunk_count: number | null;
  page_count: number | null;
  index_version: number | null;
  channel_used: string | null;
  pii_scrubbed: boolean | null;
  confidence: number | null;
}

/**
 * 后端 ``_task_out`` 把完整 ``result`` 收缩成 ``payload.result_summary``；
 * 这里只读这份摘要，不回显原文（原文也不会下发）。
 */
export function readResultSummary(task: ParseTaskOut | null): ParseResultSummary | null {
  if (!task) return null;
  const summary = asRecord(task.payload['result_summary']);
  if (!summary) return null;
  return {
    chunk_count: readNumber(summary, 'chunk_count'),
    page_count: readNumber(summary, 'page_count'),
    index_version: readNumber(summary, 'index_version'),
    channel_used: readString(summary, 'channel_used'),
    pii_scrubbed: readBoolean(summary, 'pii_scrubbed'),
    confidence: readNumber(summary, 'confidence'),
  };
}

/** 失败任务的错误码（``payload.error_code``），用于 toast / 排障展示。 */
export function readTaskErrorCode(task: ParseTaskOut | null): string | null {
  if (!task) return null;
  return readString(task.payload, 'error_code');
}

/** 文档 metadata 里的建库统计（``_public_metadata`` 会把原文换成 text_chars）。 */
export function readMetadataNumber(
  metadata: Record<string, unknown> | null | undefined,
  key: string,
): number | null {
  return readNumber(metadata, key);
}