/**
 * report 模块的展示层工具：把后端可能未冻结的 ``evidence / mastery / tasks /
 * weak_points / top_gains / suggestions`` 归一成「空 / 单值 / 键值 / 列表」四种形态。
 *
 * 只做防御式读取与文案翻译，不做业务计算，避免出现 ``undefined`` / ``NaN`` /
 * ``[object Object]``。
 *
 * 注意：这里**不再提供**「猜字段名」的 ``percentOf`` / ``countOf``。它们曾把
 * 「字段缺失」「请求失败」和「真实的 0」一律折叠成 ``0``，导致报告页把「没数据」
 * 画成「0% / 0 条」（B2 要修的假零）。数字分区请改用 ``selectors.ts`` 的
 * ``readEvidence`` / ``readMastery`` / ``readTasks`` 直读后端契约字段，
 * 缺失时返回 ``null`` 而不是 0。
 */
import type { GrowthPeriod } from './api';

/** 周期切换按钮（day / week / month）。 */
export const PERIOD_OPTIONS: ReadonlyArray<{ value: GrowthPeriod; label: string; hint: string }> = [
  { value: 'day', label: '今日', hint: '今天 00:00 起' },
  { value: 'week', label: '本周', hint: '本周一 00:00 起' },
  { value: 'month', label: '本月', hint: '本月 1 日 00:00 起' },
];

/** 后端字段名 → 中文标签；未收录的按 ``snake_case → 空格`` 兜底。 */
const FIELD_LABELS: Record<string, string> = {
  period: '周期',
  date: '日期',
  day: '日期',
  week: '周',
  month: '月',
  range: '时间范围',
  start: '开始',
  end: '结束',
  from: '起始',
  to: '当前',
  label: '标签',
  name: '名称',
  title: '标题',
  count: '数量',
  total: '合计',
  total_count: '总计',
  sample_count: '样本数',
  independent_sample_count: '独立证据',
  evidence_count: '证据条数',
  correct: '答对',
  correct_count: '答对数',
  total_attempts: '作答次数',
  accuracy: '正确率',
  rate: '比率',
  ratio: '占比',
  average: '平均值',
  avg: '平均值',
  mean: '平均值',
  median: '中位数',
  mastery_prob: '掌握概率',
  mastery_level: '掌握等级',
  mastery: '掌握度',
  knowledge_point_id: '知识点',
  knowledge_point_name: '知识点',
  weak_point_id: '薄弱点',
  severity: '严重度',
  priority: '优先级',
  score: '得分',
  gain: '提升',
  delta: '变化',
  before: '之前',
  after: '之后',
  suggestion: '建议',
  action: '下一步',
  reason: '理由',
  snapshot_id: '快照',
  snapshot_date: '快照日期',
  captured_at: '采集时间',
  created_at: '创建时间',
  metrics: '指标',
  payload: '原始数据',
  tasks_total: '任务总数',
  tasks_done: '已完成',
  done: '已完成',
  pending: '待完成',
  completion: '完成率',
  minutes: '分钟',
  used_minutes: '已用时长',
  duration: '时长',
  streak: '连续天数',
  days: '天数',
  trend: '趋势',
};

/** 用于给数字补 ``%`` 的字段名片段（后端可能返回 0.42 或 42）。 */
const PERCENT_KEY_HINTS = ['prob', 'rate', 'accuracy', 'completion', 'coverage', 'percent', 'ratio'];

/** 列表项里当标题用的字段。 */
const TITLE_KEYS = [
  'title',
  'label',
  'name',
  'knowledge_point_name',
  'knowledge_point_id',
  'weak_point_id',
  'snapshot_date',
  'date',
  'period',
  'snapshot_id',
  'id',
];

/** 列表项里当成 badge 展示的字段。 */
const TAG_KEYS = ['severity', 'priority', 'status', 'level', 'mastery_level', 'type', 'category', 'trend'];

const TAG_TONES: Record<string, string> = {
  high: 'amber',
  critical: 'violet',
  urgent: 'violet',
  medium: 'sky',
  low: 'emerald',
  weak: 'amber',
  strong: 'emerald',
  pending: 'amber',
  done: 'emerald',
  up: 'emerald',
  down: 'amber',
};

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function fieldLabel(key: string): string {
  const known = FIELD_LABELS[key];
  if (known !== undefined) return known;
  return key.split('_').join(' ');
}

export function asNumber(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(100, Math.max(0, value));
}

/** 0~1 或 0~100 的比率 → ``42%``。 */
export function percentText(value: number): string {
  return `${Math.round(clampPercent(value <= 1 ? value * 100 : value))}%`;
}

/** 404 / 403（或后端明确回 not_found）→ 视为「后端未启用」，页面给专门提示。 */
export function isBackendDisabled(
  error: { status: number; code?: string | null } | null | undefined,
): boolean {
  if (!error) return false;
  if (error.status === 404 || error.status === 403) return true;
  const code = (error.code ?? '').toLowerCase();
  return (
    code === 'not_found' ||
    code === 'not_implemented' ||
    code === 'feature_disabled' ||
    code === 'module_not_enabled'
  );
}

/** 任意标量 → 可读文本；嵌套对象最多展开两层，避免刷屏。 */
export function formatScalar(value: unknown, depth = 0): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value.trim() === '' ? '—' : value;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '—';
    return Number.isInteger(value) ? String(value) : String(Math.round(value * 100) / 100);
  }
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) {
    if (value.length === 0) return '—';
    const parts = value.slice(0, 4).map((item) => formatScalar(item, depth + 1));
    const suffix = value.length > 4 ? ` 等 ${value.length} 项` : '';
    return `${parts.join('、')}${suffix}`;
  }
  if (isRecord(value)) {
    if (depth >= 2) return '…';
    const entries = Object.entries(value).filter(([, item]) => item !== null && item !== undefined);
    if (entries.length === 0) return '—';
    return entries
      .slice(0, 3)
      .map(([key, item]) => `${fieldLabel(key)} ${formatScalar(item, depth + 1)}`)
      .join(' · ');
  }
  return String(value);
}

function formatEntryValue(key: string, value: unknown): string {
  const normalizedKey = key.toLowerCase();
  const looksLikePercent = PERCENT_KEY_HINTS.some((hint) => normalizedKey.includes(hint));
  if (looksLikePercent) {
    const numeric = asNumber(value);
    if (numeric !== null && numeric >= 0 && numeric <= 1) return percentText(numeric);
  }
  return formatScalar(value);
}

function isEmptyValue(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === 'string') return value.trim() === '';
  if (Array.isArray(value)) return value.length === 0;
  if (isRecord(value)) return Object.keys(value).length === 0;
  return false;
}

export interface SectionTag {
  key: string;
  label: string;
  tone: string;
}

export interface SectionEntry {
  key: string;
  label: string;
  value: string;
}

export interface SectionItem {
  key: string;
  title: string;
  detail: string;
  tags: SectionTag[];
}

/** 分区的四种渲染形态；``empty`` 时页面画一个「0」。 */
export type SectionShape =
  | { kind: 'empty' }
  | { kind: 'scalar'; label: string; value: string }
  | { kind: 'entries'; entries: SectionEntry[] }
  | { kind: 'list'; items: SectionItem[] };

function tagTone(value: string): string {
  return TAG_TONES[value.toLowerCase()] ?? 'outline';
}

function toListItem(item: unknown, index: number): SectionItem {
  const key = `item-${index}`;
  if (!isRecord(item)) return { key, title: formatScalar(item), detail: '', tags: [] };

  let title = '';
  let titleKey: string | null = null;
  for (const candidate of TITLE_KEYS) {
    const value = item[candidate];
    if (isEmptyValue(value)) continue;
    title = formatScalar(value);
    titleKey = candidate;
    break;
  }

  const tags: SectionTag[] = [];
  const details: string[] = [];
  for (const [field, value] of Object.entries(item)) {
    if (field === titleKey) continue;
    if (value === null || value === undefined) continue;
    if (TAG_KEYS.includes(field)) {
      const label = formatScalar(value);
      if (label !== '—') {
        tags.push({ key: field, label: `${fieldLabel(field)} ${label}`, tone: tagTone(label) });
      }
      continue;
    }
    details.push(`${fieldLabel(field)}：${formatScalar(value)}`);
  }

  return {
    key,
    title: title || `第 ${index + 1} 项`,
    detail: details.slice(0, 5).join(' · '),
    tags: tags.slice(0, 2),
  };
}

/** 把任意分区值归一成渲染形态（最多 12 条，避免报告页无限长）。 */
export function normalizeSection(value: unknown): SectionShape {
  if (isEmptyValue(value)) return { kind: 'empty' };
  if (Array.isArray(value)) {
    return { kind: 'list', items: value.slice(0, 12).map((item, index) => toListItem(item, index)) };
  }
  if (isRecord(value)) {
    const entries: SectionEntry[] = [];
    for (const [field, item] of Object.entries(value)) {
      if (item === null || item === undefined) continue;
      entries.push({
        key: field,
        label: fieldLabel(field),
        value: typeof item === 'string' && item.trim() === '' ? '—' : formatEntryValue(field, item),
      });
      if (entries.length >= 12) break;
    }
    if (entries.length === 0) return { kind: 'empty' };
    return { kind: 'entries', entries };
  }
  return { kind: 'scalar', label: '合计', value: formatScalar(value) };
}

/**
 * ISO 时间 → ``月-日 时:分``；无效值原样返回，避免显示 Invalid Date。
 *
 * 注意：这里按**浏览器本地时区**渲染。所以断言快照标题时不能写死「12/08」，
 * 要用同一个函数算期望值（CI 的 runner 是 UTC，会差 8 小时）。
 */
export function formatMoment(value: unknown): string {
  if (typeof value !== 'string' || value.trim() === '') return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}