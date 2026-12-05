/** 认证上下文（类型 + createContext），与组件分离以避免 react-refresh 与循环依赖。 */
import { createContext } from 'react';

import type { DevIdentity } from '../api/session';
import type { RegisterPayload, SpaceAccess, User } from '../api/types';

export type AuthStatus = 'loading' | 'authenticated' | 'anonymous';

export interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  spaces: SpaceAccess[];
  currentSpaceId: string | null;
  role: string | null;
  /** 是否处于「开发者登录」模式（走 X-User-Id 等开发头，不依赖 JWT 流程）。 */
  devMode: boolean;
  /** 登录页是否展示开发者登录面板。 */
  devLoginEnabled: boolean;
  login(email: string, password: string): Promise<void>;
  register(payload: RegisterPayload): Promise<User>;
  logout(): void;
  switchSpace(spaceId: string): Promise<void>;
  devLogin(identity: DevIdentity): Promise<void>;
  /** 重新拉取 /auth/me（例如切换 space 后或手动刷新）。 */
  reload(): Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);