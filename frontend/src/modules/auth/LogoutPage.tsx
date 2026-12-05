import { useEffect } from 'react';
import type { ReactElement } from 'react';

import { useAuth } from '../../kernel/auth/useAuth';
import { LoadingBlock } from '../../kernel/ui/Loading';
import './auth.css';

/**
 * ``/logout``：显式登出入口（也方便书签/快捷方式）。
 * 清掉本地会话后由 AuthProvider 负责跳登录页。
 */
export default function LogoutPage(): ReactElement {
  const { logout } = useAuth();

  useEffect(() => {
    logout();
  }, [logout]);

  return (
    <div className="auth auth--single">
      <div className="auth-card">
        <LoadingBlock label="正在退出登录…" />
      </div>
    </div>
  );
}