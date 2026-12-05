import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import {
  describeModelReason,
  getAiConfig,
  listModels,
  SAVE_WARNINGS,
  saveAiConfig,
} from './api';
import type { AiConfigOverview, AiConfigPayload } from './api';
import { SpacePolicySection } from './SpacePolicySection';
import { SpaceSettingsSection } from './SpaceSettingsSection';
import './settings.css';

interface FormState {
  modelAlias: string;
  fallbackAlias: string;
  maxTokens: string;
  temperature: string;
  enabled: boolean;
}

const EMPTY_FORM: FormState = {
  modelAlias: '',
  fallbackAlias: '',
  maxTokens: '',
  temperature: '',
  enabled: true,
};

function formFromConfig(config: AiConfigOverview): FormState {
  return {
    modelAlias: config.model_alias,
    fallbackAlias: config.fallback_alias ?? '',
    maxTokens: config.max_tokens === null ? '' : String(config.max_tokens),
    temperature: config.temperature === null ? '' : String(config.temperature),
    enabled: config.enabled,
  };
}

/**
 * 与后端 ``tutor/schemas.py`` 对齐的硬上限：先在本地拦，避免必 422 的请求。
 *（model_alias / fallback_alias ≤128；max_tokens ≤100000；temperature 0~2。）
 */
const MODEL_ALIAS_MAX = 128;
const MAX_TOKENS_LIMIT = 100_000;

/** 表单 → PUT 负载；非法输入在这里抛 Error（页面就地提示，不发请求）。 */
function toPayload(form: FormState): AiConfigPayload {
  const alias = form.modelAlias.trim();
  if (!alias) throw new Error('请选择一个模型，或手动填写模型别名（例如 tutor_main）。');
  if (alias.length > MODEL_ALIAS_MAX) {
    throw new Error(`model_alias 最多 ${MODEL_ALIAS_MAX} 个字符（当前 ${alias.length} 个）。`);
  }

  const fallback = form.fallbackAlias.trim();
  if (fallback.length > MODEL_ALIAS_MAX) {
    throw new Error(
      `fallback_alias 最多 ${MODEL_ALIAS_MAX} 个字符（当前 ${fallback.length} 个）。`,
    );
  }

  const rawMaxTokens = form.maxTokens.trim();
  const maxTokens = rawMaxTokens === '' ? null : Number(rawMaxTokens);
  if (maxTokens !== null && (!Number.isInteger(maxTokens) || maxTokens <= 0)) {
    throw new Error('max_tokens 必须是正整数（留空表示用网关默认值）。');
  }
  if (maxTokens !== null && maxTokens > MAX_TOKENS_LIMIT) {
    throw new Error(`max_tokens 不能超过 ${MAX_TOKENS_LIMIT}（后端上限）。`);
  }

  const rawTemperature = form.temperature.trim();
  const temperature = rawTemperature === '' ? null : Number(rawTemperature);
  if (
    temperature !== null &&
    (!Number.isFinite(temperature) || temperature < 0 || temperature > 2)
  ) {
    throw new Error('temperature 必须在 0 ~ 2 之间（留空表示用网关默认值）。');
  }

  return {
    model_alias: alias,
    fallback_alias: fallback === '' ? null : fallback,
    max_tokens: maxTokens,
    temperature,
    enabled: form.enabled,
  };
}

/**
 * 设置页（4 个分区）：
 * ① 网关连接（只读展示 + 如何配置 env）；
 * ② 模型选择（`GET /llm/models`，刷新 / force / 不可用原因）；
 * ③ 当前空间配置（`PUT /llm/config`，成功/失败 toast）；
 * ④ 运行状态（只读 `has_api_key` 等）。
 *
 * 无后端时三件套仍完整：错误态 + 「如何配置」说明，不会白屏。
 */
export default function SettingsPage(): ReactElement {
  const { role } = useAuth();
  const toast = useToast();
  const isAdmin = role === 'owner' || role === 'admin';

  const config = useAsyncData(getAiConfig, []);

  // 模型列表：按钮决定「下一次加载」是否 force，避免把 force 写死进依赖。
  const [modelsNonce, setModelsNonce] = useState(0);
  const forceNext = useRef(false);
  const models = useAsyncData(() => {
    const force = forceNext.current;
    forceNext.current = false;
    return listModels(force);
  }, [modelsNonce]);

  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (config.data) setForm(formFromConfig(config.data));
  }, [config.data]);

  const modelIds = useMemo(
    () => Array.from(new Set((models.data?.models ?? []).map((model) => model.id))),
    [models.data],
  );

  const refreshModels = (force: boolean): void => {
    forceNext.current = force;
    setModelsNonce((current) => current + 1);
  };

  const patchForm = (patch: Partial<FormState>): void => {
    setForm((previous) => ({ ...previous, ...patch }));
  };

  async function handleSave(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setSaveError(null);

    let payload: AiConfigPayload;
    try {
      payload = toPayload(form);
    } catch (error) {
      const message = error instanceof Error ? error.message : '表单填写有误。';
      setSaveError(message);
      toast.error(message);
      return;
    }

    setSaving(true);
    try {
      const result = await saveAiConfig(payload);
      if (result.warning) {
        toast.info(SAVE_WARNINGS[result.warning] ?? result.warning);
      } else {
        toast.success('模型配置已保存。');
      }
      config.reload();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.displayMessage
          : error instanceof Error
            ? error.message
            : '保存失败，请稍后重试。';
      setSaveError(message);
      toast.error(message);
      if (error instanceof ApiError && error.code === 'unknown_model') {
        // 让用户看到最新列表再选一次。
        refreshModels(true);
      }
    } finally {
      setSaving(false);
    }
  }

  const forbidden = config.error?.status === 403;
  const gatewayConfigured = Boolean(config.data?.base_url);

  return (
    <div className="page settings-page">
      <header className="page__header">
        <div>
          <h1 className="page__title">设置</h1>
          <p className="page__subtitle">
            AI 接入配置：网关地址与 Key 只从服务端环境变量读取（不落库、不回传前端）。
            这里可以刷新网关模型列表，并保存当前空间的模型预设。
          </p>
        </div>
        <div className="row">
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={() => refreshModels(false)}
          >
            刷新模型（缓存）
          </button>
          <button
            type="button"
            className="btn btn--primary btn--sm"
            onClick={() => refreshModels(true)}
          >
            重新读取（绕过缓存）
          </button>
        </div>
      </header>

      {/* ① 网关连接 ------------------------------------------------------- */}
      <section className="card settings-card">
        <div className="card__header">
          <h2 className="card__title">① 网关连接</h2>
          <span className={gatewayConfigured ? 'badge badge--emerald' : 'badge badge--outline'}>
            {gatewayConfigured ? '已配置地址' : '未配置'}
          </span>
        </div>

        {config.loading ? <LoadingBlock label="读取网关配置…" /> : null}

        {!config.loading && forbidden ? (
          <div className="notice notice--warn" role="status">
            <p>
              <strong>需要管理员权限</strong>
            </p>
            <p className="muted">
              只有 space 的 owner/admin 可以查看完整 AI 配置与保存模型预设；你仍可查看下方可用模型列表。
            </p>
          </div>
        ) : null}

        {!config.loading && config.error && !forbidden ? (
          <ErrorState
            error={config.error}
            title={config.error.status === 0 ? '未连接后端' : '网关配置读取失败'}
            onRetry={config.reload}
            hint="后端默认地址 http://127.0.0.1:8000；确认服务已启动、space 上下文有效。"
          />
        ) : null}

        {config.data ? (
          <dl className="settings-kv">
            <div>
              <dt>Base URL（只读，来自 APP_GATEWAY_BASE_URL）</dt>
              <dd>
                <code>{config.data.base_url || '（未配置）'}</code>
              </dd>
            </div>
            <div>
              <dt>API Key</dt>
              <dd>
                {config.data.has_api_key ? (
                  <span className="badge badge--emerald badge--sm">已配置（值不显示）</span>
                ) : (
                  <span className="badge badge--outline badge--sm">未配置</span>
                )}
              </dd>
            </div>
            <div>
              <dt>默认模型（APP_GATEWAY_DEFAULT_MODEL）</dt>
              <dd>
                <code>{config.data.default_model || '（未配置，取模型列表第一项）'}</code>
              </dd>
            </div>
            <div>
              <dt>当前 space 配置</dt>
              <dd>{config.data.config_present ? '已保存' : '使用默认值（尚未保存）'}</dd>
            </div>
          </dl>
        ) : null}

        <div className="settings-howto">
          <p className="settings-howto__title">如何配置（后端 .env，改完重启后端）</p>
          <pre className="settings-code">{`APP_GATEWAY_BASE_URL=http://127.0.0.1:8001
APP_GATEWAY_API_KEY=sk-xxxx
APP_GATEWAY_DEFAULT_MODEL=tutor_main
APP_GATEWAY_MODELS_TTL_S=60`}</pre>
          <p className="muted">
            Key 只从环境变量读取：不落库、不回传前端、不写日志。本页**没有**填写 Key
            的输入框——这是刻意的设计，避免 Key 进入数据库或浏览器历史。
          </p>
        </div>
      </section>

      {/* ② 模型选择 ------------------------------------------------------- */}
      <section className="card settings-card">
        <div className="card__header">
          <h2 className="card__title">② 模型选择</h2>
          <span className="muted">
            {models.data
              ? `来源 GET /v1/models${models.data.cached ? ' · 命中缓存' : ''}`
              : '来源 GET /v1/models'}
          </span>
        </div>

        {models.loading ? <LoadingBlock label="读取网关模型列表…" /> : null}

        {!models.loading && models.error ? (
          <ErrorState
            error={models.error}
            title="模型列表读取失败"
            onRetry={() => refreshModels(true)}
            hint="后端未启动时会显示「未连接」；配置好网关后点「重新读取」。"
          />
        ) : null}

        {!models.loading && !models.error && models.data && !models.data.available ? (
          <div className="notice notice--warn" role="status">
            <p>
              <strong>{describeModelReason(models.data.reason)}</strong>
            </p>
            {models.data.hint ? <p className="muted">{models.data.hint}</p> : null}
            <p className="muted">
              请在后端 .env 配置 <code>APP_GATEWAY_BASE_URL</code> 与{' '}
              <code>APP_GATEWAY_API_KEY</code>，重启后点「重新读取」。
            </p>
          </div>
        ) : null}

        {!models.loading &&
        !models.error &&
        models.data?.available &&
        modelIds.length === 0 ? (
          <EmptyState
            glyph="🧩"
            title="网关没有返回模型"
            description="确认网关侧已配置模型别名（例如 tutor_main），然后重新读取。"
            action={
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={() => refreshModels(true)}
              >
                重新读取
              </button>
            }
          />
        ) : null}

        {modelIds.length > 0 ? (
          <ul className="settings-models" aria-label="可用模型">
            {(models.data?.models ?? []).map((model) => {
              const active = form.modelAlias === model.id;
              return (
                <li key={model.id}>
                  <button
                    type="button"
                    className={`settings-model${active ? ' settings-model--active' : ''}`}
                    aria-pressed={active}
                    onClick={() => patchForm({ modelAlias: model.id })}
                  >
                    <span className="settings-model__id">{model.id}</span>
                    <span className="settings-model__meta">
                      {model.owned_by ? <span className="muted">{model.owned_by}</span> : null}
                      {config.data?.default_model === model.id ? (
                        <span className="badge badge--sky badge--sm">默认</span>
                      ) : null}
                      {active ? <span className="badge badge--emerald badge--sm">已选</span> : null}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        ) : null}

        {models.data?.available ? (
          <p className="muted">
            点选模型会填入下方「当前空间配置」的 model_alias；保存后对该 space 生效。
          </p>
        ) : null}
      </section>

      {/* ③ 当前空间配置 --------------------------------------------------- */}
      <section className="card settings-card">
        <div className="card__header">
          <h2 className="card__title">③ 当前空间配置</h2>
          <span
            className={
              isAdmin ? 'badge badge--emerald badge--sm' : 'badge badge--outline badge--sm'
            }
          >
            {isAdmin ? '可编辑（owner/admin）' : '只读'}
          </span>
        </div>

        {!isAdmin ? (
          <div className="notice notice--warn" role="status">
            <p className="muted">
              只有 space 管理员（owner/admin）可以查看完整配置并保存；当前角色为{' '}
              <code>{role ?? '未知'}</code>。
            </p>
          </div>
        ) : null}

        {isAdmin && config.loading ? <LoadingBlock label="读取当前空间配置…" /> : null}

        {isAdmin && !config.loading && config.error ? (
          <p className="muted">
            配置读取失败：{config.error.displayMessage}
            <button type="button" className="btn btn--ghost btn--sm" onClick={config.reload}>
              重试
            </button>
          </p>
        ) : null}

        {isAdmin && config.data ? (
          <form className="settings-form" onSubmit={handleSave}>
            <div className="settings-form__grid">
              <div className="field">
                <label htmlFor="settings-model-alias">model_alias（主模型）</label>
                {modelIds.length > 0 ? (
                  <select
                    id="settings-model-alias"
                    className="select"
                    value={form.modelAlias}
                    onChange={(event) => patchForm({ modelAlias: event.target.value })}
                  >
                    {form.modelAlias === '' || !modelIds.includes(form.modelAlias) ? (
                      <option value={form.modelAlias}>
                        {form.modelAlias
                          ? `${form.modelAlias}（不在网关列表）`
                          : '（请选择模型）'}
                      </option>
                    ) : null}
                    {modelIds.map((id) => (
                      <option key={id} value={id}>
                        {id}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    id="settings-model-alias"
                    className="input"
                    value={form.modelAlias}
                    maxLength={MODEL_ALIAS_MAX}
                    placeholder="例如 tutor_main（网关不可达时可手动填写）"
                    onChange={(event) => patchForm({ modelAlias: event.target.value })}
                  />
                )}
                <p className="field__hint">
                  网关可达时后端会校验该别名在 /v1/models 内，否则返回 422 unknown_model；
                  最长 {MODEL_ALIAS_MAX} 个字符。
                </p>
              </div>

              <div className="field">
                <label htmlFor="settings-fallback-alias">fallback_alias（备用模型，可空）</label>
                <input
                  id="settings-fallback-alias"
                  className="input"
                  value={form.fallbackAlias}
                  maxLength={MODEL_ALIAS_MAX}
                  placeholder="例如 tutor_lite"
                  onChange={(event) => patchForm({ fallbackAlias: event.target.value })}
                />
                <p className="field__hint">
                  主模型熔断时按该别名降级回答；最长 {MODEL_ALIAS_MAX} 个字符。
                </p>
              </div>

              <div className="field">
                <label htmlFor="settings-max-tokens">max_tokens（可空）</label>
                <input
                  id="settings-max-tokens"
                  className="input"
                  type="number"
                  min={1}
                  max={MAX_TOKENS_LIMIT}
                  step={1}
                  value={form.maxTokens}
                  placeholder="例如 900"
                  onChange={(event) => patchForm({ maxTokens: event.target.value })}
                />
                <p className="field__hint">留空用网关默认值；上限 {MAX_TOKENS_LIMIT}。</p>
              </div>

              <div className="field">
                <label htmlFor="settings-temperature">temperature（0 ~ 2，可空）</label>
                <input
                  id="settings-temperature"
                  className="input"
                  type="number"
                  min={0}
                  max={2}
                  step={0.1}
                  value={form.temperature}
                  placeholder="例如 0.3"
                  onChange={(event) => patchForm({ temperature: event.target.value })}
                />
              </div>
            </div>

            <label className="checkbox settings-form__checkbox">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(event) => patchForm({ enabled: event.target.checked })}
              />
              启用该 space 的 LLM 调用（关闭后 tutor 相关调用会被拒绝）
            </label>

            {saveError ? (
              <p className="field__error" role="alert">
                {saveError}
              </p>
            ) : null}

            <div className="row">
              <button type="submit" className="btn btn--primary" disabled={saving}>
                {saving ? '保存中…' : '保存配置'}
              </button>
              <button
                type="button"
                className="btn btn--ghost"
                disabled={saving}
                onClick={() => {
                  if (config.data) setForm(formFromConfig(config.data));
                  setSaveError(null);
                }}
              >
                重置表单
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {/* 空间设置（名称 / 学段）：owner 改学段会按新学段重算该空间的默认配置，
          所以放在「当前空间配置」之后、空间策略之前。 */}
      <SpaceSettingsSection />

      {/* 空间策略（platform 配置热更：tutor / aqse / capacity / parse_routing /
          external_egress 五段 + 版本历史回滚）。放在只读运行状态之前，让"能改的
          东西"聚在一起；自带折叠，默认展开。 */}
      <SpacePolicySection />

      {/* ④ 运行状态（只读） ------------------------------------------------ */}
      <section className="card settings-card">
        <div className="card__header">
          <h2 className="card__title">④ 运行状态（只读）</h2>
          <span className="muted">由后端环境变量决定，页面不可修改</span>
        </div>
        <dl className="settings-kv">
          <div>
            <dt>APP_GATEWAY_API_KEY</dt>
            <dd>
              {config.data?.has_api_key ? (
                <span className="badge badge--emerald badge--sm">已配置</span>
              ) : (
                <span className="badge badge--outline badge--sm">未配置</span>
              )}
            </dd>
          </div>
          <div>
            <dt>APP_GATEWAY_BASE_URL</dt>
            <dd>
              <code>{config.data?.base_url || '（未配置）'}</code>
            </dd>
          </div>
          <div>
            <dt>模型发现</dt>
            <dd>
              {models.data?.available
                ? `可用（${models.data.models.length} 个模型）`
                : describeModelReason(models.data?.reason)}
            </dd>
          </div>
          <div>
            <dt>安全说明</dt>
            <dd className="muted">
              接口只返回 has_api_key 布尔值；Key 只存在于后端进程环境，既不落库也不回传前端。
            </dd>
          </div>
        </dl>
      </section>
    </div>
  );
}