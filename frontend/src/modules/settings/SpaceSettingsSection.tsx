/**
 * settings 模块 · 「空间设置」卡片。
 *
 * 只做两件事（都走 ``PATCH /identity/spaces/{id}``，仅 owner/admin）：
 * 1. 改空间名；
 * 2. 改学段 ``stage_tag``——**必须先二次确认**。
 *
 * 为什么改学段要确认（后端 ``identity/service.py::update_space`` 的实际语义）：
 * - ``stage_tag`` 变化且未显式传 ``settings`` 时，后端用**新学段的默认配置整体覆盖**
 *   该空间的 ``settings``，本空间之前手调的 tutor/aqse/capacity 等自定义值会丢；
 * - 旧学段下生成的题目与知识图谱沿用旧 ``stage_tag``，新学段的题库/图谱列表里
 *   **可能看不到它们**（不是删数据，是过滤条件变了）。
 *
 * 保存成功后刷新 ``useAuth().reload()``（重拉 /auth/me 拿最新 spaces）并提示
 * 「重新进入」：令牌里的 space 没变，但各模块缓存的配置/资源需要重新加载。
 *
 * 学段下拉与 ``SpaceRequired`` / admin 建空间表共用 ``kernel/stage``，
 * 中文名映射只有一份；后端 ``stage_profiles`` 读不到时回落到内置白名单。
 */
import { useEffect, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import {
  STAGE_TAG_RE,
  allowedStageKeysFromDetails,
  fetchStageProfileKeys,
  resolveStageKeys,
  stageLabel,
  stageOptions,
} from '../../kernel/stage';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { patchSpace } from './api';

/** 与后端 ``identity/utils.py::validate_space_name`` 一致。 */
const NAME_MAX = 120;

export function SpaceSettingsSection(): ReactElement {
  const { spaces, currentSpaceId, role, reload } = useAuth();
  const toast = useToast();

  // 后端 ``_assert_owner_or_admin``：owner / 空间 admin / 平台管理员都可写。
  const canEdit = role === 'owner' || role === 'admin';

  const space =
    spaces.find((item) => item.space.space_id === currentSpaceId)?.space ?? null;

  const stages = useAsyncData(() => fetchStageProfileKeys(), [currentSpaceId]);
  const stageKeys = resolveStageKeys(stages.data);
  const options = stageOptions(stageKeys);

  const [name, setName] = useState('');
  const [stageTag, setStageTag] = useState('');
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  /** 非空 = 正在等用户确认学段切换（文案必须写明覆盖与不可见风险）。 */
  const [pendingStage, setPendingStage] = useState<string | null>(null);
  /** 保存成功后的「请重新进入」提示。 */
  const [saved, setSaved] = useState(false);
  /** 后端 422 ``unknown_stage_tag`` 回传的可选学段。 */
  const [unknownStage, setUnknownStage] = useState<string[]>([]);

  // 当前空间变了 / 服务端值变了就重新播种表单，避免把 A 空间的草稿存到 B 空间。
  // 注意：保存成功后 ``reload()`` 也会改这里的依赖值（name/stage_tag），所以这个
  // effect 不能碰 ``saved``，否则刚弹出的「请重新进入」提示会立刻被吞掉。
  useEffect(() => {
    setName(space?.name ?? '');
    setStageTag(space?.stage_tag ?? '');
    setFormError(null);
    setPendingStage(null);
    setUnknownStage([]);
  }, [space?.space_id, space?.name, space?.stage_tag]);

  // 真正换了空间才清掉上一轮的保存提示。
  useEffect(() => {
    setSaved(false);
  }, [space?.space_id]);

  const stageChanged = space !== null && stageTag !== '' && stageTag !== space.stage_tag;

  async function saveSpace(changingStage: boolean): Promise<void> {
    if (!space) return;
    setSaving(true);
    setFormError(null);

    try {
      const updated = await patchSpace(space.space_id, {
        name: name.trim(),
        // 学段没变就不传：后端会把「传了 stage_tag」当变更语义处理。
        ...(changingStage ? { stage_tag: stageTag } : {}),
      });
      setPendingStage(null);
      setSaved(true);
      // 重拉 /auth/me：spaces 里的 name/stage_tag 是最新的，侧边栏与空间下拉同步。
      await reload().catch(() => undefined);
      toast.success(
        changingStage
          ? `空间「${updated.name}」已保存，学段已切换为「${stageLabel(updated.stage_tag)}」。请重新进入空间以加载新学段的配置与资源。`
          : `空间「${updated.name}」已保存。`,
      );
    } catch (error) {
      setPendingStage(null);
      if (error instanceof ApiError) {
        setFormError(error.displayMessage);
        toast.error(error.displayMessage);
        if (error.code === 'unknown_stage_tag') {
          setUnknownStage(allowedStageKeysFromDetails(error.details));
          // 后端白名单与本地不一致：重新拉一次下拉，避免再撞同一个 422。
          stages.reload();
        }
      } else {
        const message =
          error instanceof Error ? error.message : '保存空间设置失败，请稍后重试。';
        setFormError(message);
        toast.error(message);
      }
    } finally {
      setSaving(false);
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    if (!space || saving) return;
    setFormError(null);
    setUnknownStage([]);

    const trimmed = name.trim();
    if (!trimmed) {
      setFormError('空间名称不能为空。');
      return;
    }
    if (trimmed.length > NAME_MAX) {
      setFormError(`空间名称最长 ${NAME_MAX} 个字符（当前 ${trimmed.length} 个）。`);
      return;
    }
    if (!stageTag) {
      setFormError('请选择学段。');
      return;
    }
    if (!STAGE_TAG_RE.test(stageTag)) {
      setFormError('学段标签不合法，请从下拉里选择。');
      return;
    }

    if (stageChanged && pendingStage !== stageTag) {
      // 第一次点保存：先展示风险确认，确认后再真正发 PATCH。
      setPendingStage(stageTag);
      return;
    }
    void saveSpace(stageChanged);
  };

  return (
    <section className="card settings-card">
      <div className="card__header">
        <div>
          <h2 className="card__title">空间设置</h2>
          <p className="muted settings-policy__lead">
            当前空间（<code>PATCH /identity/spaces/&#123;id&#125;</code>）：改名称、改学段。
            学段决定该空间默认的导师策略、出题难度、每日容量与题库/图谱可见范围。
          </p>
        </div>
        <span
          className={
            canEdit ? 'badge badge--emerald badge--sm' : 'badge badge--outline badge--sm'
          }
        >
          {canEdit ? '可编辑（owner/admin）' : '只读'}
        </span>
      </div>

      {!space ? (
        <div className="notice notice--warn" role="status">
          <p>
            <strong>还没有可编辑的空间上下文</strong>
          </p>
          <p className="muted">
            当前令牌里没有 space_id（例如开发者会话未带 X-Space-Id）。先用正常账号登录并选择一个空间，
            再回到这里修改名称与学段。
          </p>
        </div>
      ) : null}

      {space ? (
        <>
          <dl className="settings-kv">
            <div>
              <dt>space_id</dt>
              <dd>
                <code>{space.space_id}</code>
              </dd>
            </div>
            <div>
              <dt>当前学段</dt>
              <dd>
                {stageLabel(space.stage_tag)}（<code>{space.stage_tag}</code>） · 我的角色{' '}
                <code>{role ?? '未知'}</code>
              </dd>
            </div>
            <div>
              <dt>类型 kind / owner</dt>
              <dd>
                <code>{space.kind}</code> · <code>{space.owner_user_id}</code>
              </dd>
            </div>
          </dl>

          {!canEdit ? (
            <div className="notice notice--warn" role="status">
              <p className="muted">
                只有该空间的 owner/admin（或平台管理员）可以改名与切换学段；当前角色为{' '}
                <code>{role ?? '未知'}</code>，下面是只读展示。
              </p>
            </div>
          ) : null}

          {saved ? (
            <div className="notice notice--success" role="status">
              <p>
                <strong>已保存。</strong>
              </p>
              <p className="muted">
                空间名称/学段变更后，各模块需要按新配置重新加载数据（题目、图谱、计划都按学段过滤）。
                建议立即刷新页面重新进入。
              </p>
              <div className="row">
                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={() => window.location.reload()}
                >
                  立即刷新
                </button>
                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  onClick={() => setSaved(false)}
                >
                  稍后
                </button>
              </div>
            </div>
          ) : null}

          <form className="settings-form" onSubmit={handleSubmit} noValidate>
            <div className="settings-form__grid">
              <div className="field">
                <label htmlFor="space-settings-name">空间名称 name（必填，≤{NAME_MAX} 字符）</label>
                <input
                  id="space-settings-name"
                  className="input"
                  value={name}
                  maxLength={NAME_MAX}
                  disabled={!canEdit || saving}
                  placeholder="例如：高二（3）班 · 数学小组"
                  onChange={(event) => {
                    setName(event.target.value);
                    setFormError(null);
                  }}
                />
              </div>

              <div className="field">
                <label htmlFor="space-settings-stage">学段 stage_tag（必填）</label>
                <select
                  id="space-settings-stage"
                  className="select"
                  value={stageTag}
                  disabled={!canEdit || saving || options.length === 0}
                  onChange={(event) => {
                    setStageTag(event.target.value);
                    setPendingStage(null);
                    setUnknownStage([]);
                    setFormError(null);
                  }}
                >
                  {/* 现有空间的学段可能不在后端白名单里（历史数据）：保留它能被看到。 */}
                  {stageTag !== '' && !options.some((option) => option.value === stageTag) ? (
                    <option value={stageTag}>{stageLabel(stageTag)}（{stageTag}，当前值）</option>
                  ) : null}
                  {options.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}（{option.value}）
                    </option>
                  ))}
                </select>

                {stages.loading ? (
                  <p className="field__hint">正在读取后端学段配置（stage_profiles）…</p>
                ) : null}

                {!stages.loading && stages.error ? (
                  <p className="field__hint">
                    学段列表读取失败（{stages.error.code}），已回落到内置白名单：
                    {stageKeys.map((key) => stageLabel(key)).join(' / ')}。
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      disabled={saving}
                      onClick={stages.reload}
                    >
                      重试
                    </button>
                  </p>
                ) : null}

                {!stages.loading && !stages.error && stages.data?.length === 0 ? (
                  <p className="field__hint">
                    后端 stage_profiles 为空，使用内置白名单：
                    {stageKeys.map((key) => stageLabel(key)).join(' / ')}。
                  </p>
                ) : null}
              </div>
            </div>

            {formError ? (
              <p className="field__error" role="alert">
                {formError}
              </p>
            ) : null}

            {unknownStage.length > 0 ? (
              <div className="notice notice--warn" role="status">
                <p>后端不接受所选学段（422 unknown_stage_tag）。</p>
                <p className="muted">
                  可选学段：
                  {unknownStage.map((key) => `${stageLabel(key)}（${key}）`).join(' / ')}
                </p>
              </div>
            ) : null}

            {pendingStage ? (
              <div className="notice notice--warn" role="status">
                <p>
                  <strong>确认把学段从「{stageLabel(space.stage_tag)}」切换到「{stageLabel(pendingStage)}」？</strong>
                </p>
                <p className="muted">
                  切换学段会用新学段默认配置覆盖本空间自定义设置，且旧学段的题目/图谱可能不可见。
                  后端在学段变化且未提供 settings 时会整体重算 spaces.settings，本页无法撤销这一步。
                </p>
                <div className="row">
                  <button
                    type="button"
                    className="btn btn--danger btn--sm"
                    disabled={saving}
                    onClick={() => void saveSpace(true)}
                  >
                    {saving ? '保存中…' : '确认切换并保存'}
                  </button>
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    disabled={saving}
                    onClick={() => setPendingStage(null)}
                  >
                    取消
                  </button>
                </div>
              </div>
            ) : null}

            <div className="row">
              <button
                type="submit"
                className="btn btn--primary"
                disabled={!canEdit || saving || stages.loading || options.length === 0}
              >
                {saving ? '保存中…' : stageChanged ? '保存（需确认学段切换）' : '保存空间设置'}
              </button>
              <button
                type="button"
                className="btn btn--ghost"
                disabled={!canEdit || saving}
                onClick={() => {
                  setName(space.name);
                  setStageTag(space.stage_tag);
                  setPendingStage(null);
                  setUnknownStage([]);
                  setFormError(null);
                }}
              >
                重置
              </button>
              {stageChanged ? (
                <span className="muted">学段将从「{stageLabel(space.stage_tag)}」变为「{stageLabel(stageTag)}」</span>
              ) : null}
            </div>
          </form>

          {saving ? <LoadingBlock label="保存空间设置…" /> : null}
        </>
      ) : null}
    </section>
  );
}