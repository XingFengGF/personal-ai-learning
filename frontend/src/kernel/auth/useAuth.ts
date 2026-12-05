import { useContext } from 'react';

import type { AuthContextValue } from './authContext';
import { AuthContext } from './authContext';

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) {
    throw new Error('useAuth() 必须在 <AuthProvider> 内部使用');
  }
  return value;
}