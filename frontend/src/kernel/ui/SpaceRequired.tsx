import type { ReactElement } from 'react';

import { useToast } from './Toast';
import { useAuth } from '../auth/useAuth';
import { ApiError } from '../api/client';

/**
 * 「已登录但没有 space」的兜底页。
 *
 * 后端每个业务请求都只认 token 里的 ``space_id``，没有 space 一律 401
 * ``space_required``。与其让用户看一堆 401，不如在这里明确提示并给出选择。
 */
export function SpaceRequired({ moduleTitle }: { moduleTitle: string }): ReactElement {
  const { spaces, switchSpace, devMode } = useAuth();
  const toast = useToast();

  const choose = async (spaceId: string): Promise<void> => {
    try {
      await switchSpace(spaceId);
      toast.success('已切换学习空间');
    } catch (error) {
      toast.error(error instanceof ApiError ? error.displayMessage : '切换空间失败');
    }
  };

  return (
    <div className="space-required">
      <div className="card">
        <h1 className="card__title">「{moduleTitle}」需要一个学习空间</h1>
        <p className="card__subtitle">
          你的账号还没有加入任何空间，或当前令牌里没有 space_id。业务接口都要求 space
          上下文，选择一个空间后即可继续。
        </p>

        {spaces.length > 0 ? (
          <ul className="space-list">
            {spaces.map((item) => (
              <li key={item.space.space_id} className="space-list__item">
                <div>
                  <strong>{item.space.name}</strong>
                  <span className="muted">
                    {item.space.stage_tag} · {item.role}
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
          <div className="notice notice--warn">
            <p>账号下没有可用空间。</p>
            <p className="muted">
              {devMode
                ? '当前是开发者会话：在登录页重新填写一个存在的 X-Space-Id 即可。'
                : '请联系空间 owner 邀请你加入，或先创建一个学习空间。'}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}