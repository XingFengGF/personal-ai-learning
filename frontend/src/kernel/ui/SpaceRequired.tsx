import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { ApiError, api } from '../api/client';
import type { Space } from '../api/types';
import { useAuth } from '../auth/useAuth';
import { useAsyncData } from '../hooks/useAsyncData';
import {
  STAGE_TAG_RE,
  allowedStageKeysFromDetails,
  fetchStageProfileKeys,
  resolveStageKeys,
  stageLabel,
  stageOptions,
} from '../stage';
import { useToast } from './Toast';

/**
 * 「已登录但没有 space」的兜底页。
 *
 * 后端每个业务请求都只认 token 里的 ``space_id``，没有 space 一律 401
 * ``space_required``。与其让用户看一堆 401，不如在这里明确提示 + 给出两条出路：
 *
 * 1. **选择已有空间**（``spaces`` 非空，只是当前令牌没带 space）；
 * 2. **创建第一个空间**（``spaces`` 为空，例如刚被激活的新账号 / 空库管理员）——
 *    表单直接调 ``POST /identity/spaces``，成功后 ``switchSpace`` 进入该空间。
 *
 * 第 2 条是空库死锁的解法：admin 模块虽然能建空间，但它自己也 ``requiresSpace``，
 * 所以必须在这里就能建。
 */

/** 与后端 ``identity/utils.py::validate_space_name`` 一致。 */
const NAME_MAX = 120;

interface CreateSpacePayload {
  name: string;
  stage_tag: string;
  kind: string;
}

/** ``POST /identity/spaces``：创建者自动成为该空间的 owner 成员。 */
function createSpace(payload: CreateSpacePayload): Promise<Space> {
  return api.post<Space>('/identity/spaces', payload);
}

export function SpaceRequired({ moduleTitle }: { moduleTitle: string }): ReactElement {
  const { spaces, switchSpace, devMode, reload } = useAuth();
  const toast = useToast();

  /**
   * 学段白名单来自 ``config/stage_profiles``。
   *
   * 该接口有 ``space_guard``：当前既然没有 space，401 ``space_required`` 就是预期
   * 结果，所以带 ``skipAuthRefresh`` 探测（不让一次 401 触发会话刷新/登出），
   * 失败时回落到 kernel 内置白名单（:data:`STAGE_KEYS`）。
   */
  const stages = useAsyncData(() => fetchStageProfileKeys({ skipAuthRefresh: true }), []);
  const stageKeys = resolveStageKeys(stages.data);
  const options = stageOptions(stageKeys);

  const [name, setName] = useState('');
  const [stageTag, setStageTag] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  /** 后端 422 ``unknown_stage_tag`` 回传的可选学段（为空表示不是该错误）。 */
  const [unknownStage, setUnknownStage] = useState<string[]>([]);

  // 用户没手选时默认第一个（内置顺序 middle → high → college → …）。
  const selectedStage = stageTag !== '' ? stageTag : (options[0]?.value ?? '');

  const choose = async (spaceId: string): Promise<void> => {
    try {
      await switchSpace(spaceId);
      toast.success('已切换学习空间');
    } catch (error) {
      toast.error(error instanceof ApiError ? error.displayMessage : '切换空间失败');
    }
  };

  const handleCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (creating) return;
    setFormError(null);
    setUnknownStage([]);

    const trimmedName = name.trim();
    if (!trimmedName) {
      setFormError('请填写空间名称。');
      return;
    }
    if (trimmedName.length > NAME_MAX) {
      setFormError(`空间名称最多 ${NAME_MAX} 个字符（当前 ${trimmedName.length} 个）。`);
      return;
    }
    if (!selectedStage) {
      setFormError('请选择学段。');
      return;
    }
    if (!STAGE_TAG_RE.test(selectedStage)) {
      setFormError('学段标签不合法，请从下拉里选择。');
      return;
    }

    setCreating(true);
    try {
      const created = await createSpace({
        name: trimmedName,
        stage_tag: selectedStage,
        kind: 'individual',
      });
      setName('');

      try {
        await switchSpace(created.space_id);
        toast.success(
          `已创建空间「${created.name}」（${stageLabel(created.stage_tag)}）并进入。`,
        );
      } catch (switchError) {
        // 空间已经建好了，只是令牌没切过去：别让用户以为创建失败。
        await reload().catch(() => undefined);
        const message =
          switchError instanceof ApiError
            ? switchError.displayMessage
            : '切换到新空间失败。';
        setFormError(
          `空间「${created.name}」已创建，但自动切换失败：${message} 请在左侧空间下拉里手动选择它。`,
        );
        toast.error('空间已创建，但自动切换失败，请在空间下拉里选择它。');
      }
    } catch (error) {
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
          error instanceof Error ? error.message : '创建空间失败，请稍后重试。';
        setFormError(message);
        toast.error(message);
      }
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-required">
      <div className="card">
        <h1 className="card__title">「{moduleTitle}」需要一个学习空间</h1>
        <p className="card__subtitle">
          你的账号还没有加入任何空间，或当前令牌里没有 space_id。业务接口都要求 space
          上下文，选择一个空间或创建一个新空间后即可继续。
        </p>

        {spaces.length > 0 ? (
          <ul className="space-list">
            {spaces.map((item) => (
              <li key={item.space.space_id} className="space-list__item">
                <div>
                  <strong>{item.space.name}</strong>
                  <span className="muted">
                    {stageLabel(item.space.stage_tag)} · {item.role}
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={() => void choose(item.space.space_id)}
                >
                  进入
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <div className="stack">
            <div className="notice notice--warn">
              <p>账号下没有可用空间。</p>
              <p className="muted">
                {devMode
                  ? '当前是开发者会话（X-User-Id 头）：创建空间需要真实的账号记录，请用正常登录的账号操作。'
                  : '你可以在下面直接创建第一个学习空间；创建者会自动成为该空间的 owner。'}
              </p>
            </div>

            <form className="stack" onSubmit={(event) => void handleCreate(event)} noValidate>
              <h2 className="card__title">创建一个学习空间</h2>

              <div className="field">
                <label htmlFor="space-create-name">空间名称（必填，≤{NAME_MAX} 字符）</label>
                <input
                  id="space-create-name"
                  className="input"
                  value={name}
                  maxLength={NAME_MAX}
                  placeholder="例如：我的高二数学"
                  disabled={creating}
                  onChange={(event) => setName(event.target.value)}
                />
              </div>

              <div className="field">
                <label htmlFor="space-create-stage">学段（必填）</label>
                <select
                  id="space-create-stage"
                  className="select"
                  value={selectedStage}
                  disabled={creating || options.length === 0}
                  onChange={(event) => {
                    setStageTag(event.target.value);
                    setUnknownStage([]);
                    setFormError(null);
                  }}
                >
                  {options.length === 0 ? <option value="">（没有可用学段）</option> : null}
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
                    读不到后端学段配置（{stages.error.code}），先按内置白名单展示：
                    {stageKeys.map((key) => stageLabel(key)).join(' / ')}。进入空间后可在
                    「设置 · 空间设置」里看到后端实际配置。
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      disabled={creating}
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

              <div className="row">
                <button type="submit" className="btn btn--primary" disabled={creating}>
                  {creating ? '创建中…' : '创建并进入'}
                </button>
                <span className="muted">
                  创建后你是该空间的 owner，可再邀请成员或修改学段。
                </span>
              </div>
            </form>
          </div>
        )}
      </div>
    </div>
  );
}