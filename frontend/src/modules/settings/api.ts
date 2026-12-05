/**
 * settings 模块 API 层：AI 网关模型发现 + 当前 space 的模型预设。
 *
 * 后端契约（挂在 ``/api/v1/tutor``）：
 * - ``GET  /llm/models?force=false`` —— 任一已登录 space 成员可读；
 *   网关不可达/401/超时返回 ``available=false`` + ``reason``/``hint``，不是 5xx。
 * - ``GET  /llm/config`` —— 仅 owner/admin；返回完整配置与 ``has_api_key``（bool），
 *   **永远不含 Key 本身**。
 * - ``PUT  /llm/config`` —— 仅 owner/admin；网关可达时校验 ``model_alias`` 在
 *   ``/v1/models`` 列表内（否则 422 ``unknown_model``），不可达时保存并返回
 *   ``warning``。
 *
 * 只用 ``kernel/api/client``（统一鉴权、错误信封、401 刷新）；PUT 走导出的
 * ``request()``，因为 ``api`` 只封装了 get/post。
 */
import { api, request } from '../../kernel/api/client';
import type { Space } from '../../kernel/api/types';

export interface ModelEntry {
  id: string;
  owned_by: string | null;
}

export interface ModelsResponse {
  available: boolean;
  models: ModelEntry[];
  default_model: string;
  cached: boolean;
  base_url_configured: boolean;
  api_key_configured: boolean;
  reason: string | null;
  hint: string | null;
}

export interface AiConfigOverview {
  space_id: string;
  model_alias: string;
  fallback_alias: string | null;
  max_tokens: number | null;
  temperature: number | null;
  enabled: boolean;
  updated_at: string | null;
  config_present: boolean;
  base_url: string;
  has_api_key: boolean;
  default_model: string;
  models_available: boolean;
  available_models: ModelEntry[];
  models_reason: string | null;
  models_hint: string | null;
}

export interface AiConfigPayload {
  model_alias: string;
  fallback_alias: string | null;
  max_tokens: number | null;
  temperature: number | null;
  enabled: boolean;
}

export interface AiConfigSaveResponse {
  space_id: string;
  model_alias: string;
  fallback_alias: string | null;
  max_tokens: number | null;
  temperature: number | null;
  enabled: boolean;
  updated_at: string | null;
  warning: string | null;
  base_url: string;
  has_api_key: boolean;
  default_model: string;
}

/** ``GET /tutor/llm/models``；``force`` 绕过后端 60s 进程内缓存。 */
export function listModels(force = false): Promise<ModelsResponse> {
  return api.get<ModelsResponse>('/tutor/llm/models', { query: { force } });
}

/** ``GET /tutor/llm/config``（仅 owner/admin）。 */
export function getAiConfig(): Promise<AiConfigOverview> {
  return api.get<AiConfigOverview>('/tutor/llm/config');
}

/** ``PUT /tutor/llm/config``（仅 owner/admin）。 */
export function saveAiConfig(payload: AiConfigPayload): Promise<AiConfigSaveResponse> {
  return request<AiConfigSaveResponse>('/tutor/llm/config', {
    method: 'PUT',
    json: payload,
  });
}

/** 后端稳定 ``reason`` 码 → 人话。 */
export const MODEL_REASONS: Record<string, string> = {
  gateway_not_configured: '未配置网关地址',
  gateway_unreachable: '网关不可达',
  gateway_timeout: '网关响应超时',
  gateway_unauthorized: '网关拒绝鉴权（Key 无效或缺失）',
  gateway_http_error: '网关返回错误状态',
  gateway_bad_payload: '网关 /v1/models 响应格式异常',
};

export function describeModelReason(reason: string | null | undefined): string {
  if (!reason) return '网关不可用';
  return MODEL_REASONS[reason] ?? reason;
}

/** 保存成功但跳过校验时的后端 warning 码 → 人话。 */
export const SAVE_WARNINGS: Record<string, string> = {
  gateway_unreachable_validation_skipped:
    '网关当前不可达：已跳过模型名校验直接保存。网关恢复后请回来点「重新读取模型」确认别名存在。',
  gateway_no_models_validation_skipped:
    '网关可用但没有返回模型列表：已跳过模型名校验直接保存。',
};

// -------------------------------------------------------------- 空间自身设置

/** ``PATCH /identity/spaces/{id}`` 的 body（后端 ``SpacePatchRequest``）。 */
export interface SpacePatchPayload {
  name?: string;
  /** 只传变更后的学段；不传 = 不动学段（也就不会重算 settings）。 */
  stage_tag?: string;
}

/**
 * `PATCH /identity/spaces/{id}` —— 改空间名 / 学段（仅 owner/admin）。
 *
 * 关键后端语义（``identity/service.py::update_space``）：
 * - ``stage_tag`` 真的变了且没同时给 ``settings`` 时，后端会用**新学段的默认配置
 *   整体覆盖** ``spaces.settings``，因此前端必须二次确认后再发；
 * - 学段变化后 ``ConfigRegistry`` 会按新 settings 重新同步，旧学段下生成的
 *   题目/知识图谱沿用旧 ``stage_tag``，在新学段的列表里可能不可见。
 */
export function patchSpace(spaceId: string, payload: SpacePatchPayload): Promise<Space> {
  return request<Space>(`/identity/spaces/${encodeURIComponent(spaceId)}`, {
    method: 'PATCH',
    json: payload,
  });
}