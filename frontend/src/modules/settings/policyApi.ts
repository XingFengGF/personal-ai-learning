/**
 * settings 模块 · 空间策略（platform 配置热更）API 层。
 *
 * 后端契约（``app/modules/platform/api.py``，挂在 ``/api/v1/platform``）：
 *
 * | 功能           | 接口 | 权限 |
 * | -------------- | ---- | ---- |
 * | 读某段生效值   | `GET  /config/{section}`            | 任一 space 成员（`RequireContext`）|
 * | 发布/热更某段  | `PUT  /config/{section}`            | owner/admin（`AdminWriteContext`）|
 * | 版本快照列表   | `GET  /config/versions?limit&offset`| owner/admin（`AdminContext`）|
 * | 回滚到某版本   | `POST /config/rollback/{version}`   | owner/admin（`AdminWriteContext`）|
 *
 * 关键细节（读后端源码后确认，前端据此设计）：
 *
 * - `PUT` 的 body 是 ``{value: {...}, note?: string|null}``；``value`` 是**补丁**而非全量，
 *   服务端先与当前生效值 ``deep_merge`` 再校验（``config_service._apply``），所以可以只发
 *   用户改过的那几个键。
 * - 校验失败的形状是 ``422 config_schema_invalid``，``details`` 里同时给
 *   ``section`` / ``fields``（点号路径数组）/ ``errors``（``{path, message}`` 数组）。
 *   注意它**不是** pydantic 的 ``loc/msg`` 形状，所以 ``ApiError.fieldIssues`` 拿不到
 *   路径——本模块自己解析，见 :func:`readConfigIssues`。
 * - 段名大小写敏感且后端对未知段"原样通过"，所以前端固定只操作这 5 个段。
 * - 回滚的 ``version`` 是 ``ConfigVersion.version``（自增行号），不是注册表版本号；
 *   响应里的 ``registry_version`` 才是热更注册表的版本。
 */
import { ApiError, api, request } from '../../kernel/api/client';

const PLATFORM = '/platform';

/** 本页管理的 5 个配置段（``scheduler`` / ``budget`` 不在本页范围）。 */
export const POLICY_SECTIONS = [
  'tutor',
  'aqse',
  'capacity',
  'parse_routing',
  'external_egress',
] as const;

export type PolicySection = (typeof POLICY_SECTIONS)[number];

/** 后端 ``ConfigSectionResponse``。 */
export interface ConfigSectionResponse {
  section: string;
  space_id: string | null;
  value: Record<string, unknown>;
  registry_version: number;
}

/** 后端 ``ConfigPublishResponse``（比读接口多一个 ``config_version_rows``）。 */
export interface ConfigPublishResponse extends ConfigSectionResponse {
  config_version_rows: number;
}

/** 后端 ``ConfigService._version_row`` 的行（普通 dict，无 Pydantic 模型）。 */
export interface ConfigVersionRow {
  version: number;
  section: string;
  scope: string | null;
  space_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  change_note: string | null;
  created_by: string | null;
  created_at: string | null;
}

/** 后端 ``rollback_config`` 的响应。 */
export interface ConfigRollbackResponse {
  rolled_back_to: number;
  registry_version: number;
  space_id: string | null;
}

/**
 * 后端 ``EXTERNAL_SECTION``：非本服务发起的整树快照，**不能**作为回滚目标
 * （``config_service.rollback`` 会抛 422 ``config_rollback_external``）。
 */
export const EXTERNAL_SECTION = '*';

/** `GET /platform/config/{section}` —— 当前 space 的生效值（成员可读）。 */
export function getConfigSection(section: PolicySection): Promise<ConfigSectionResponse> {
  return api.get<ConfigSectionResponse>(`${PLATFORM}/config/${section}`);
}

/**
 * `PUT /platform/config/{section}` —— 发布补丁（仅 owner/admin）。
 *
 * ``value`` 只需带改动的键；服务端负责 merge + 校验 + 落库 + 热更 + 记版本。
 */
export function putConfigSection(
  section: PolicySection,
  value: Record<string, unknown>,
  note?: string | null,
): Promise<ConfigPublishResponse> {
  return request<ConfigPublishResponse>(`${PLATFORM}/config/${section}`, {
    method: 'PUT',
    json: { value, note: note ?? null },
  });
}

/** `GET /platform/config/versions` —— 版本快照（仅 owner/admin）。 */
export function listConfigVersions(limit = 20, offset = 0): Promise<ConfigVersionRow[]> {
  return api.get<ConfigVersionRow[]>(`${PLATFORM}/config/versions`, {
    query: { limit, offset },
  });
}

/** `POST /platform/config/rollback/{version}` —— 回滚（仅 owner/admin）。 */
export function rollbackConfig(version: number): Promise<ConfigRollbackResponse> {
  return request<ConfigRollbackResponse>(`${PLATFORM}/config/rollback/${version}`, {
    method: 'POST',
  });
}

// ------------------------------------------------------------------ 422 解析

/** 一条字段级校验问题：``path`` 是后端点号路径，例如 ``aqse.difficulty_range``。 */
export interface ConfigIssue {
  path: string;
  message: string;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : null;
}

/**
 * 从 ``422 config_schema_invalid`` 里抽出字段级问题。
 *
 * 兼容两种形状：
 * 1. 本后端：``details.errors = [{path, message}]``（``details.fields`` 是同一批 path）；
 * 2. pydantic 兜底：``details.errors = [{loc: [...], msg}]``。
 *
 * 两种都拿不到时返回空数组，调用方回退到 ``ApiError.displayMessage``。
 */
export function readConfigIssues(error: ApiError): ConfigIssue[] {
  // 形状 2 的兜底：pydantic 的 RequestValidationError 把 ``details`` 直接放成数组。
  if (Array.isArray(error.details)) {
    const fromList: ConfigIssue[] = [];
    for (const raw of error.details) {
      const item = asRecord(raw);
      if (!item) continue;
      const message = pickString(item, 'msg') ?? pickString(item, 'message');
      if (!message) continue;
      fromList.push({
        path: (pickString(item, 'path') ?? formatLoc(item['loc'])) || 'value',
        message,
      });
    }
    if (fromList.length > 0) return fromList;
  }

  const details = asRecord(error.details);
  if (!details) return [];

  const issues: ConfigIssue[] = [];
  const rawErrors = details['errors'];
  if (Array.isArray(rawErrors)) {
    for (const raw of rawErrors) {
      const item = asRecord(raw);
      if (!item) continue;
      const message = pickString(item, 'message') ?? pickString(item, 'msg');
      if (!message) continue;
      const path = pickString(item, 'path') ?? formatLoc(item['loc']);
      issues.push({ path: path || 'value', message });
    }
  }
  if (issues.length > 0) return issues;

  // 只有 fields 列表（无 message）时的降级：至少让用户看到哪些字段不合法。
  const rawFields = details['fields'];
  if (Array.isArray(rawFields)) {
    for (const raw of rawFields) {
      if (typeof raw === 'string' && raw.trim()) {
        issues.push({ path: raw, message: '校验未通过' });
      }
    }
  }
  return issues;
}

function pickString(record: Record<string, unknown>, key: string): string | null {
  const value = record[key];
  return typeof value === 'string' && value.trim() ? value : null;
}

function formatLoc(raw: unknown): string {
  if (!Array.isArray(raw)) return '';
  const parts = raw
    .filter((part): part is string => typeof part === 'string')
    .filter((part) => !['body', 'path', 'query', 'header', 'cookie'].includes(part));
  return parts.join('.');
}