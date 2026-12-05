/**
 * 学段（``stage_tag``）常量 + 后端 ``stage_profiles`` 白名单读取。
 *
 * 为什么收在 kernel 一处：学段下拉同时出现在
 * 1. ``kernel/ui/SpaceRequired``（**没有 space** 时创建第一个空间）；
 * 2. ``modules/settings/SpaceSettingsSection``（owner 改当前空间学段）；
 * 3. ``modules/admin/AdminSpacesPage``（管理员建空间）。
 * 中文名映射与「未知键回退显示 key」的规则只能有一份，否则三处会漂移。
 *
 * 后端契约（``backend/app/modules/identity/service.py`` + ``platform/api.py``）：
 * - ``GET /api/v1/platform/config/stage_profiles`` 返回
 *   ``{section, space_id, value, registry_version}``，``value`` 形如
 *   ``{"middle": {...}, "high": {...}, ...}``；``value`` 里 ``_`` 前缀的是内部
 *   占位键（如 ``vocational._note``），这里按 tag 正则过滤掉；
 * - 该接口依赖 ``space_guard``：**没有 space 上下文一律 401 space_required**。
 *   所以 ``SpaceRequired`` 里探测它必须带 ``skipAuthRefresh``（见
 *   :func:`fetchStageProfileKeys`），否则一次 401 会触发会话刷新 / 登出；
 * - 建/改空间时后端按 ``stage_profiles`` 的键 + ``stage_aliases``（``mixed``）
 *   做白名单校验，未知学段返回 ``422 unknown_stage_tag``，``details.allowed``
 *   带可选学段。
 *
 * 这里只读「学段键」，不读 profile 内容：profile 的字段归 platform 配置，
 * settings 模块的「空间策略」区块已经在管。
 */
import { api } from './api/client';

/**
 * 学段 → 中文名。
 *
 * 只覆盖后端默认配置里出现的键（``middle/high/college/vocational/adult``）与
 * 配置声明的别名 ``mixed``；配置新增学段时由 :func:`stageLabel` 回退显示原始 key，
 * 因此**不需要**为了新增学段改前端代码。
 */
export const STAGE_LABELS: Readonly<Record<string, string>> = {
  middle: '初中',
  high: '高中',
  college: '大学',
  vocational: '中职',
  adult: '成人',
  mixed: '混合（跨学段）',
};

/**
 * 内置学段白名单（顺序即下拉展示顺序）。
 *
 * 只在「读不到后端配置」时使用，例如没有 space 上下文的兜底页。
 */
export const STAGE_KEYS: readonly string[] = [
  'middle',
  'high',
  'college',
  'vocational',
  'adult',
];

/** ``stage_aliases``：能建空间、但没有独立 profile 的别名校验标签。 */
export const STAGE_ALIASES: readonly string[] = ['mixed'];

/** 与后端 ``identity/utils.py::STAGE_TAG_RE`` 一致（蛇形小写，2~32 位）。 */
export const STAGE_TAG_RE = /^[a-z][a-z0-9_]{1,31}$/;

/** ``stage_tag`` → 中文名；未知键（含空值）回退成原始 key / 占位文案。 */
export function stageLabel(tag: string | null | undefined): string {
  const key = (tag ?? '').trim();
  if (!key) return '未知学段';
  return STAGE_LABELS[key] ?? key;
}

/** 下拉选项。 */
export interface StageOption {
  value: string;
  label: string;
}

/**
 * tag 列表 → 下拉选项（自动去重、过滤不合法/重复键）。
 *
 * 后端返回未知键时用 :func:`stageLabel` 回退显示 key，不会被吞掉：这样配置里
 * 新增的学段在界面上「看得见」，只是暂时没有中文名。
 */
export function stageOptions(keys: readonly string[]): StageOption[] {
  const seen = new Set<string>();
  const options: StageOption[] = [];
  for (const raw of keys) {
    const value = (raw ?? '').trim();
    if (!value || seen.has(value) || !STAGE_TAG_RE.test(value)) continue;
    seen.add(value);
    options.push({ value, label: stageLabel(value) });
  }
  return options;
}

/**
 * 后端 ``stage_profiles`` 的键 → 稳定顺序的展示列表。
 *
 * 规则：先按 :data:`STAGE_KEYS` 的内置顺序排已知学段，再按字典序补后端新增的键。
 * 读不到（``null`` / 空数组）时回落到内置白名单，保证下拉永远可用。
 */
export function resolveStageKeys(backendKeys: readonly string[] | null | undefined): string[] {
  const available = new Set<string>();
  for (const raw of backendKeys ?? []) {
    const value = (raw ?? '').trim();
    if (value && STAGE_TAG_RE.test(value)) available.add(value);
  }
  if (available.size === 0) return [...STAGE_KEYS];

  const canonical = STAGE_KEYS.filter((key) => available.has(key));
  const extras = [...available].filter((key) => !STAGE_KEYS.includes(key)).sort();
  return [...canonical, ...extras];
}

/** ``config/stage_profiles`` 响应里我们真正用到的字段。 */
interface StageProfilesResponse {
  section?: unknown;
  space_id?: unknown;
  value?: unknown;
  registry_version?: unknown;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

/**
 * 拉后端 ``stage_profiles`` 的学段键（白名单）。
 *
 * ``skipAuthRefresh``：
 * - ``false``（默认，settings 页用）：正常走 client 的「401 先刷新再重放」，
 *   会话过期能自愈；
 * - ``true``（``SpaceRequired`` 用）：**没有 space 时该接口必然 401
 *   ``space_required``**，这是预期结果而不是会话失效，所以让 client 直接把它当
 *   业务错误抛出，避免无意义的 refresh 轮转，更避免开发者会话被广播登出。
 *
 * 失败时抛 ``ApiError``，由调用方决定是否回落到 :data:`STAGE_KEYS`。
 */
export async function fetchStageProfileKeys(
  options: { skipAuthRefresh?: boolean } = {},
): Promise<string[]> {
  const response = await api.get<StageProfilesResponse>('/platform/config/stage_profiles', {
    skipAuthRefresh: options.skipAuthRefresh === true,
  });
  const profiles = asRecord(response?.value);
  if (profiles === null) return [];
  return Object.keys(profiles).filter((key) => STAGE_TAG_RE.test(key));
}

/**
 * 从 ``422 unknown_stage_tag`` 的 ``details.allowed`` 里取后端实际可选学段。
 *
 * 拿不到（形状变了 / 不是这个错误）返回空数组，调用方回落到现有下拉。
 */
export function allowedStageKeysFromDetails(details: unknown): string[] {
  const record = asRecord(details);
  const allowed = record?.['allowed'];
  if (!Array.isArray(allowed)) return [];
  const keys: string[] = [];
  for (const item of allowed) {
    if (typeof item === 'string' && STAGE_TAG_RE.test(item.trim())) keys.push(item.trim());
  }
  return keys;
}