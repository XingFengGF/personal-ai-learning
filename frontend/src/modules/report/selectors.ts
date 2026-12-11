/**
 * 成长报告的**字段直读**层：把 ``/platform/growth/{overview,report}`` 的响应
 * 按后端真实契约读成强类型值，不再用「猜字段名」的启发式。
 *
 * 为什么不复用 ``labels.ts`` 的 ``percentOf`` / ``countOf``：那两个函数会在
 * 「字段缺失」「字段为 0」「请求失败」三种情况下**都返回 0**，于是页面把
 * 「没有数据」画成「0% / 0 条」——这就是 B2 要修的「前端假零」。
 * 本文件的原则是：**读不到就返回 ``null``，绝不把「缺失」折叠成 0**。
 *
 * 字段来源（后端权威定义）：
 * - ``backend/app/modules/platform/schemas.py`` 的 ``Growth*`` 系列模型；
 * - ``backend/app/modules/platform/growth.py::build_overview`` 的组装处。
 *
 * 关键区分：
 * - ``mastery.count === 0`` ⇒ 该账号还没有任何知识点状态，后端会把
 *   ``avg_mastery_prob`` 兜底成 ``0.0``（``growth.py:329-335``），此时
 *   ``0%`` 是**假零**，必须显示成「无数据」；
 * - ``tasks.planned === 0`` ⇒ 本周期真的没有排任务，``0`` 是**真零**，必须显示 0；
 * - 请求失败 ⇒ 页面显示「加载失败」，不显示任何数字。
 */
import { isRecord } from './labels';

/** 计入「独立掌握」的证据类型；与后端 4.2 六档表一致，也与 practice/evidence.ts 同源。 */
export const INDEPENDENT_EVIDENCE_TYPES = ['E1', 'E4', 'E5'] as const;

/** 契约里的六个档位（``kernel/contracts/evidence.py``）：出现任一即说明 by_type 没漂。 */
const KNOWN_EVIDENCE_TYPES = ['E1', 'E2', 'E3', 'E4', 'E5', 'E6'] as const;

/** 证据分桶：``{E1: 3, E2: 0, ...}``。 */
export interface EvidenceBreakdown {
  /** 窗口内证据总条数；字段缺失 → ``null``。 */
  total: number | null;
  /** 独立证据条数（E1+E4+E5）；``by_type`` 缺失 → ``null``。 */
  independent: number | null;
  /** 按证据类型计数；缺失 → 空对象。 */
  byType: Readonly<Record<string, number>>;
}

/** 掌握度汇总。 */
export interface MasterySummary {
  /**
   * 平均掌握概率（0~1）。``count === 0`` 时**强制返回 ``null``**：
   * 后端在这种情况下会写死 0.0，直接展示就是假零。
   */
  avgProb: number | null;
  /** 纳入统计的知识点个数；字段缺失 → ``null``。 */
  pointCount: number | null;
  /** 五级分布；缺失 → 空对象。 */
  levelCounts: Readonly<Record<string, number>>;
}

/** 任务汇总。 */
export interface TaskSummary {
  /** 本周期排的任务数；``0`` 是真实结果，不是缺失。 */
  planned: number | null;
  done: number | null;
  /** ``capacity_ledger`` 已用分钟；缺失 → ``null``。 */
  usedMinutes: number | null;
}

/** 快照里用来做标题的时间戳。 */
export interface SnapshotPeriod {
  /** ``period_start``（UTC ISO）；缺失 → ``null``，页面显示「—」而不是瞎猜别的字段。 */
  periodStart: string | null;
  /** ``period_type``（day/week/month）；缺失 → ``null``。 */
  periodType: string | null;
}

function toFiniteNumber(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  // 后端把整数计数序列化成 number，但历史快照 payload 里可能出现字符串。
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function toCount(value: unknown): number | null {
  const parsed = toFiniteNumber(value);
  if (parsed === null) return null;
  // 计数在契约里是非负**整数**；负数 / 小数 / NaN 都视为脏数据，按缺失处理。
  // （旧实现用 ``Math.trunc`` 把 2.9 变成 2，和这条注释说的相反。）
  if (!Number.isInteger(parsed) || parsed < 0) return null;
  return parsed;
}

/** ``avg_mastery_prob``：0~1 的比率。超出 [0, 1] 视为脏数据。 */
function toProb(value: unknown): number | null {
  const parsed = toFiniteNumber(value);
  if (parsed === null) return null;
  if (parsed < 0 || parsed > 1) return null;
  return parsed;
}

function toCountMap(value: unknown): Record<string, number> {
  const result: Record<string, number> = {};
  if (!isRecord(value)) return result;
  for (const [key, raw] of Object.entries(value)) {
    const count = toCount(raw);
    if (count !== null) result[key] = count;
  }
  return result;
}

/** ``evidence`` 分区：``{total, by_type}``。 */
export function readEvidence(value: unknown): EvidenceBreakdown {
  if (!isRecord(value)) {
    return { total: null, independent: null, byType: {} };
  }
  const byType = toCountMap(value.by_type);
  const total = toCount(value.total);
  // 空 ``by_type: {}``、或者只含契约外的未知档位码（形状漂移）时，都不能把
  // 求和结果 0 当成「独立证据 0 条」——那正是要消灭的假零。判定基准是「出现了
  // 至少一个**认识**的档位码（E1–E6）」：认识就说明契约没漂，缺的档位=没这类
  // 证据，按 0 补；一个认识的都没有 → ``null``（未知）。
  const hasKnownType = KNOWN_EVIDENCE_TYPES.some((code) => code in byType);
  let independent: number | null = null;
  if (hasKnownType) {
    independent = 0;
    for (const code of INDEPENDENT_EVIDENCE_TYPES) {
      independent += byType[code] ?? 0;
    }
  }
  return { total, independent, byType };
}

/**
 * 快照列表：只认顶层数组、``{items: [...]}``、``{snapshots: [...]}``。
 *
 * ``snapshots`` 是 ``report/api.ts`` 里 ``GrowthSnapshotList`` 声明的信封，
 * ``{items}`` 是通用分页信封；两种都要认，否则真实响应会被当成「读不懂」丢掉。
 * 其它形状（``{items:null}`` / ``{total:0}`` / 换了字段名）返回 ``null``。
 */
export function readSnapshotItems(value: unknown): unknown[] | null {
  if (Array.isArray(value)) return value;
  if (isRecord(value)) {
    if (Array.isArray(value.items)) return value.items;
    if (Array.isArray(value.snapshots)) return value.snapshots;
  }
  // 注意：``{items: null}`` / ``{total: 0}`` 都落在这里。返回 ``[]`` 会让页面
  // 显示「最近 0 条」，那是把「读不懂」画成「真没有」。
  return null;
}

/**
 * 三个数字分区都读得出来才算「完整」——报告页只在完整时才把 overview 当主来源。
 *
 * 为什么不用 ``hasReadableMetrics`` 选源：后端 200 但只回填了一个分区
 * （``{evidence:{total:0}}``）时，那个 0 与 report 的 12 会打架；混着读就成了
 * 「卡片 0 / 分区 12」。宁可整体退到 report，也不要逐字段拼一个新对象。
 * 真实的空周是**三个分区都在**（都是 0），所以不会误判。
 */
export function hasCompleteMetrics(value: unknown): boolean {
  if (!isRecord(value)) return false;
  const evidence = readEvidence(value.evidence);
  const mastery = readMastery(value.mastery);
  const tasks = readTasks(value.tasks);
  return (
    (evidence.total !== null || evidence.independent !== null) &&
    (mastery.pointCount !== null || mastery.avgProb !== null) &&
    tasks.planned !== null
  );
}

/** ``mastery`` 分区：``{count, avg_mastery_prob, level_counts}``。 */
export function readMastery(value: unknown): MasterySummary {
  if (!isRecord(value)) {
    return { avgProb: null, pointCount: null, levelCounts: {} };
  }
  const pointCount = toCount(value.count);
  // count 为 0（或缺失）时后端的 ``avg_mastery_prob`` 是兜底 0.0，不是「掌握度 0%」：
  // ``growth.py:329-335`` 在 ``count == 0`` 时硬编码 0.0。缺失 count 时同理——
  // 没有任何证据能证明这个 0.0 是真的，宁可显示「—」也不编一个 0%。
  // 代价：后端若哪天不再返回 count，合法的 72% 也会变「—」；那是契约漂移，
  // 应当由契约测试暴露，而不是让前端猜。
  const hasPoints = pointCount !== null && pointCount > 0;
  return {
    avgProb: hasPoints ? toProb(value.avg_mastery_prob) : null,
    pointCount,
    levelCounts: toCountMap(value.level_counts),
  };
}

/** ``tasks`` 分区：``{planned, done, avg_minutes, used_minutes}``。 */
export function readTasks(value: unknown): TaskSummary {
  if (!isRecord(value)) return { planned: null, done: null, usedMinutes: null };
  return {
    planned: toCount(value.planned),
    done: toCount(value.done),
    usedMinutes: toCount(value.used_minutes),
  };
}

/** ``weak_points`` → 条数；不是数组 → ``null``（区别于空数组的 0）。 */
export function readWeakPointCount(value: unknown): number | null {
  return Array.isArray(value) ? value.length : null;
}

/** 快照列表项：只认 ``period_start`` / ``period_type``，不猜 ``date`` / ``created_at``。 */
export function readSnapshotPeriod(item: unknown): SnapshotPeriod {
  if (!isRecord(item)) return { periodStart: null, periodType: null };
  const start = item.period_start;
  const type = item.period_type;
  return {
    periodStart: typeof start === 'string' && start.trim() !== '' ? start : null,
    periodType: typeof type === 'string' && type.trim() !== '' ? type : null,
  };
}

/** 0~1 比率 → ``72%``；``null`` → ``—``（缺失不写成 0%）。 */
export function formatPercent(value: number | null): string {
  if (value === null) return '—';
  const clamped = Math.min(1, Math.max(0, value));
  return `${Math.round(clamped * 100)}%`;
}

/** 计数 → ``8``；``null`` → ``—``（缺失不写成 0）。 */
export function formatCount(value: number | null): string {
  return value === null ? '—' : String(value);
}

/** 单元格状态：页面靠它决定画「…」「加载失败」「—」还是数字。 */
export type StatState = 'loading' | 'error' | 'empty' | 'value';

/**
 * 数字单元格的状态判定。
 *
 * ``error`` 优先于 ``empty``：请求失败时**不能**用「无数据」掩盖，
 * 否则用户会以为「这周真的 0 条」。
 */
export function statStateOf(loading: boolean, failed: boolean, value: number | null): StatState {
  if (loading) return 'loading';
  if (failed) return 'error';
  if (value === null) return 'empty';
  return 'value';
}

/** 按状态把数字渲染成文本；``value`` 由调用方给格式化函数（百分比 / 计数）。 */
export function statText(
  state: StatState,
  value: number | null,
  formatter: (input: number | null) => string,
): string {
  if (state === 'loading') return '…';
  if (state === 'error') return '加载失败';
  if (state === 'empty') return '—';
  return formatter(value);
}