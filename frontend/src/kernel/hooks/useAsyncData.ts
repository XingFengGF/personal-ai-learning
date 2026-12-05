/**
 * 极简数据加载 hook：把「loading / error / data / reload」四件套收敛到一处，
 * 各模块不必重复写 try/finally + 竞态保护。
 *
 * 用法：
 *   const tasks = useAsyncData(() => listTodayTasks(), [spaceId]);
 *   tasks.loading / tasks.error / tasks.data / tasks.reload()
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { DependencyList } from 'react';

import { ApiError } from '../api/client';

export interface AsyncResult<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

interface AsyncOptions {
  /** false 时不发请求（例如还没有 space_id / questionId）。 */
  enabled?: boolean;
}

interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
}

function asApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError({
    status: 0,
    code: 'unexpected_error',
    message: error instanceof Error ? error.message : String(error),
  });
}

export function useAsyncData<T>(
  loader: () => Promise<T>,
  deps: DependencyList,
  options: AsyncOptions = {},
): AsyncResult<T> {
  const enabled = options.enabled !== false;
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState<AsyncState<T>>({
    data: null,
    error: null,
    loading: enabled,
  });

  // loader 每次渲染都是新函数，用 ref 保存最新版本，避免把它放进依赖数组。
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    if (!enabled) {
      setState({ data: null, error: null, loading: false });
      return () => undefined;
    }

    let cancelled = false;
    setState((previous) => ({ ...previous, loading: true, error: null }));

    loaderRef
      .current()
      .then((data) => {
        if (!cancelled) setState({ data, error: null, loading: false });
      })
      .catch((error: unknown) => {
        if (!cancelled) setState({ data: null, error: asApiError(error), loading: false });
      });

    return () => {
      cancelled = true;
    };
    // deps 由调用方声明（长度需稳定），nonce 用于手动 reload。
  }, [enabled, nonce, ...deps]);

  const reload = useCallback(() => setNonce((current) => current + 1), []);

  return { ...state, reload };
}