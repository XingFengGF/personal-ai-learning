/**
 * 认证状态机。
 *
 * - 启动时读 localStorage：有 token 就 ``GET /identity/auth/me`` 恢复身份；
 *   只有开发头就走「开发者会话」（后端 ``dev_auth_enabled`` 时可用）。
 * - 登录后若令牌里没有 space_id 但账号有 space，自动 ``switch-space`` 一次，
 *   否则所有业务接口都会 401 ``space_required``（后端每个请求只认 token 内的 space）。
 * - **登录 / 开发者登录**的 401 是业务错误（``invalid_credentials`` 等），``client.ts``
 *   不会广播，由登录表单就地提示；只有已登录后的业务请求 refresh 失败才广播
 *   ``unauthorized``，这里清状态并跳登录页，同时把当前路径塞进 ``?next=``，登录后原路返回。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import { ApiError } from '../api/client';
import * as identityApi from '../api/identity';
import {
  clearSession,
  getSession,
  setDevIdentity,
  setTokens,
  subscribeUnauthorized,
} from '../api/session';
import type { DevIdentity } from '../api/session';
import type { RegisterPayload, SpaceAccess, User } from '../api/types';
import { useToast } from '../ui/Toast';
import { AuthContext } from './authContext';
import type { AuthStatus, AuthContextValue } from './authContext';

interface AuthState {
  status: AuthStatus;
  user: User | null;
  spaces: SpaceAccess[];
  currentSpaceId: string | null;
  role: string | null;
  devMode: boolean;
}

const ANONYMOUS: AuthState = {
  status: 'anonymous',
  user: null,
  spaces: [],
  currentSpaceId: null,
  role: null,
  devMode: false,
};

/** 开发者登录面板开关：dev 构建默认开；生产用 VITE_ENABLE_DEV_LOGIN=true 显式打开。 */
const DEV_LOGIN_ENABLED =
  import.meta.env.DEV || import.meta.env.VITE_ENABLE_DEV_LOGIN === 'true';

function syntheticDevUser(identity: DevIdentity): User {
  return {
    user_id: identity.userId,
    email: 'dev@local',
    display_name: '开发者会话',
    is_active: true,
    platform_role: 'dev',
  };
}

export function AuthProvider({ children }: { children: ReactNode }): ReactElement {
  const [state, setState] = useState<AuthState>(() => ({
    ...ANONYMOUS,
    status: 'loading',
  }));
  const navigate = useNavigate();
  const location = useLocation();
  const locationRef = useRef(location);
  locationRef.current = location;
  const toast = useToast();

  /**
   * 拉 /auth/me，必要时自动切到第一个 space。
   *
   * ``skipAuthRefresh`` 用于开发者会话：dev 头被后端拒绝（401 ``invalid_dev_header``）
   * 属于「这次开发者登录无效」，不该广播「登录已过期」并清掉已有会话。
   */
  const syncFromServer = useCallback(
    async (allowSpaceSwitch: boolean, skipAuthRefresh = false): Promise<void> => {
      let me = await identityApi.me({ skipAuthRefresh });
      let currentSpaceId = me.current_space_id;
      let spaces = me.spaces;

      const firstSpace = spaces[0];
      if (allowSpaceSwitch && !currentSpaceId && firstSpace) {
        const tokens = await identityApi.switchSpace(firstSpace.space.space_id);
        setTokens(tokens);
        me = await identityApi.me({ skipAuthRefresh });
        currentSpaceId = me.current_space_id;
        spaces = me.spaces;
      }

      const currentRole =
        spaces.find((item) => item.space.space_id === currentSpaceId)?.role ?? 'member';

      setState({
        status: 'authenticated',
        user: me.user,
        spaces,
        currentSpaceId,
        role: currentRole,
        devMode: Boolean(getSession()?.dev),
      });
    },
    [],
  );

  const restore = useCallback(async (): Promise<void> => {
    const session = getSession();
    if (session === null) {
      setState(ANONYMOUS);
      return;
    }

    if (session.dev) {
      try {
        await syncFromServer(false, true);
      } catch {
        // 后端不可达 / 开发头无效：保留一个可用的前端会话，页面自己展示错误。
        setState({
          status: 'authenticated',
          user: syntheticDevUser(session.dev),
          spaces: [],
          currentSpaceId: session.dev.spaceId,
          role: session.dev.role,
          devMode: true,
        });
      }
      return;
    }

    try {
      await syncFromServer(true);
    } catch (error) {
      clearSession();
      setState(ANONYMOUS);
      // 401 已经由 client 广播处理（会 toast + 跳登录），这里不重复提示。
      const isUnauthorized = error instanceof ApiError && error.status === 401;
      if (!isUnauthorized) {
        const message =
          error instanceof ApiError && error.status === 0
            ? '无法连接后端，已退出登录状态。'
            : '登录状态已失效，请重新登录。';
        toast.push(message, 'error');
      }
    }
  }, [syncFromServer, toast]);

  // 启动恢复（只跑一次）。
  useEffect(() => {
    void restore();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 401 广播 → 清状态 + 跳登录（带 next）。
  useEffect(
    () =>
      subscribeUnauthorized(() => {
        setState(ANONYMOUS);
        const { pathname, search } = locationRef.current;
        const isLoginPage = pathname === '/login' || pathname.startsWith('/login/');
        const next = isLoginPage ? '' : `?next=${encodeURIComponent(`${pathname}${search}`)}`;
        toast.push('登录已过期，请重新登录。', 'error');
        navigate(`/login${next}`, { replace: true });
      }),
    [navigate, toast],
  );

  const login = useCallback(
    async (email: string, password: string): Promise<void> => {
      const tokens = await identityApi.login(email, password);
      setTokens(tokens);
      await syncFromServer(true);
    },
    [syncFromServer],
  );

  const register = useCallback(
    (payload: RegisterPayload): Promise<User> => identityApi.register(payload),
    [],
  );

  const logout = useCallback((): void => {
    clearSession();
    setState(ANONYMOUS);
    navigate('/login', { replace: true });
  }, [navigate]);

  const switchSpace = useCallback(
    async (spaceId: string): Promise<void> => {
      const tokens = await identityApi.switchSpace(spaceId);
      setTokens(tokens);
      await syncFromServer(false);
    },
    [syncFromServer],
  );

  const devLogin = useCallback(
    async (identity: DevIdentity): Promise<void> => {
      setDevIdentity(identity);
      try {
        // 开发者登录本身是「会话建立」：401 不走全局「登录已过期」广播。
        await syncFromServer(false, true);
      } catch {
        setState({
          status: 'authenticated',
          user: syntheticDevUser(identity),
          spaces: [],
          currentSpaceId: identity.spaceId,
          role: identity.role,
          devMode: true,
        });
      }
    },
    [syncFromServer],
  );

  const reload = useCallback(async (): Promise<void> => {
    await syncFromServer(false);
  }, [syncFromServer]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status: state.status,
      user: state.user,
      spaces: state.spaces,
      currentSpaceId: state.currentSpaceId,
      role: state.role,
      devMode: state.devMode,
      devLoginEnabled: DEV_LOGIN_ENABLED,
      login,
      register,
      logout,
      switchSpace,
      devLogin,
      reload,
    }),
    [state, login, register, logout, switchSpace, devLogin, reload],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}