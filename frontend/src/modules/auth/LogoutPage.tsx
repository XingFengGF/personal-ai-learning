import { useEffect } from 'react';
import type { ReactElement } from 'react';

import { useAuth } from '../../kernel/auth/useAuth';
import { LoadingBlock } from '../../kernel/ui/Loading';
import './auth.css';

/**
 * ``/logout``：显式登出入口（也方便书签/快捷方式）。
 *
 * ``logout()`` 会先调后端 ``POST /identity/auth/logout`` 吊销 refresh token
 * （失败也继续），再清本地会话；跳登录页由 AuthProvider 负责。
 */
export default function LogoutPage(): ReactElement {
  const { logout } = useAuth();

  useEffect(() => {
    // logout 是异步的（先吊销、再清理、再跳转），这里不等它：LoadingBlock 会一直显示到跳转。
    void logout();
  }, [logout]);

  return (
    <div className="auth auth--single">
      <div className="auth-card">
        <LoadingBlock label="正在退出登录（已通知服务端吊销令牌）…" />
      </div>
    </div>
  );
}