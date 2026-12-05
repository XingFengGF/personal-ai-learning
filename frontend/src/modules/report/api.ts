/**
 * report 模块的数据获取：成长报告（/platform/growth）。
 *
 * 约定同 dashboard：只用 ``kernel/api/client`` 的 ``api.get``，路径相对 ``VITE_API_BASE_URL``
 * （默认 ``/api/v1``），因此这里的 ``/platform/growth/...`` 实际请求
 * ``/api/v1/platform/growth/...``。
 *
 * 后端可能尚未挂载这三个接口（404/403）：本文件不吞错误，交给 ``useAsyncData``
 * 归一成 ``ApiError``，由页面渲染 ``ErrorState`` + 「后端未启用」提示，不白屏。
 * 字段形状也未最终冻结，故除 ``period`` 外一律按 ``unknown`` 交给展示层防御式读取。
 */
import { api } from '../../kernel/api/client';

/** 报告周期：日 / 周 / 月。 */
export type GrowthPeriod = 'day' | 'week' | 'month';

/** 报告里约定的六个分区。 */
export type GrowthSectionKey =
  | 'evidence'
  | 'mastery'
  | 'tasks'
  | 'weak_points'
  | 'top_gains'
  | 'suggestions';

/**
 * 分区值的形状由后端决定（数字 / 对象 / 数组都可能），
 * 页面统一走 ``labels.ts`` 的 ``normalizeSection`` 归一。
 */
export type GrowthSection = unknown;

/** ``GET /platform/growth/overview`` */
export interface GrowthOverview {
  period?: string;
  evidence?: GrowthSection;
  mastery?: GrowthSection;
  tasks?: GrowthSection;
  weak_points?: GrowthSection;
  top_gains?: GrowthSection;
  suggestions?: GrowthSection;
  [key: string]: unknown;
}

/** ``GET /platform/growth/report``（结构与 overview 同源，均含六分区）。 */
export type GrowthReport = GrowthOverview;

/** ``GET /platform/growth/snapshots`` 的单条快照（字段按需防御式读取）。 */
export interface GrowthSnapshot {
  snapshot_id?: string | null;
  period?: string | null;
  snapshot_date?: string | null;
  captured_at?: string | null;
  created_at?: string | null;
  metrics?: Record<string, unknown> | null;
  payload?: Record<string, unknown> | null;
  [key: string]: unknown;
}

/** 快照列表：可能是 ``{items:[]}``，也可能直接是数组，页面两种都兼容。 */
export interface GrowthSnapshotList {
  items?: GrowthSnapshot[] | null;
  snapshots?: GrowthSnapshot[] | null;
  total?: number | null;
  [key: string]: unknown;
}

/** 三个接口的共同前缀。 */
export const GROWTH_PATH = '/platform/growth';

/** ``GET /platform/growth/overview?period=week`` */
export function getGrowthOverview(period: GrowthPeriod = 'week'): Promise<GrowthOverview> {
  return api.get<GrowthOverview>(`${GROWTH_PATH}/overview`, { query: { period } });
}

/** ``GET /platform/growth/report?period=week`` */
export function getGrowthReport(period: GrowthPeriod = 'week'): Promise<GrowthReport> {
  return api.get<GrowthReport>(`${GROWTH_PATH}/report`, { query: { period } });
}

/** ``GET /platform/growth/snapshots?limit=12``（默认只取最近 12 条） */
export function listGrowthSnapshots(limit = 12): Promise<GrowthSnapshotList> {
  return api.get<GrowthSnapshotList>(`${GROWTH_PATH}/snapshots`, { query: { limit } });
}