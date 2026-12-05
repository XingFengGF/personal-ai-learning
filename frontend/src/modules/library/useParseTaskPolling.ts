/**
 * 解析任务轮询：**2 秒一次，终态即停**。
 *
 * - 轮询失败（网络 / 404 / 401 等）不会无限重试，而是把错误交给页面，由用户点「恢复轮询」；
 * - ``failed`` / ``cancelled`` 是终态，但后端允许重试：``retry()`` 调
 *   ``POST /parse-tasks/{id}/retry`` 后重新开始轮询；
 * - 组件卸载 / 任务切换时清理定时器，避免把旧任务的结果写进新面板。
 */
import { useCallback, useEffect, useRef, useState } from 'react';

import type { ApiError } from '../../kernel/api/client';

import { getParseTask, retryParseTask } from './api';
import type { ParseTaskOut } from './api';
import { asApiError } from './errors';
import { isTerminalTaskStatus } from './format';

export const PARSE_POLL_INTERVAL_MS = 2000;

interface PollingOptions {
  /** 拿到终态快照时回调一次（用于刷新列表 / toast）。 */
  onTerminal?: (task: ParseTaskOut) => void;
}

export interface ParseTaskPolling {
  /** 最近一次轮询快照；任务切换时先清空。 */
  task: ParseTaskOut | null;
  /** 轮询/重试错误。任务本身可能仍在后端运行。 */
  pollError: ApiError | null;
  /** 是否仍在等待下一次轮询。 */
  polling: boolean;
  /** 正在调用 retry 接口。 */
  retrying: boolean;
  /** 轮询中断后恢复（只重新拉状态，不重复提交任务）。 */
  resume: () => void;
  /** 对 failed / cancelled 任务发起后端重试，成功后继续轮询。 */
  retry: () => Promise<void>;
}

export function useParseTaskPolling(
  taskId: string | null,
  options: PollingOptions = {},
): ParseTaskPolling {
  const [task, setTask] = useState<ParseTaskOut | null>(null);
  const [pollError, setPollError] = useState<ApiError | null>(null);
  const [polling, setPolling] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [nonce, setNonce] = useState(0);

  // 回调每次渲染都可能变，用 ref 存最新版，避免它成为 effect 依赖。
  const onTerminalRef = useRef(options.onTerminal);
  onTerminalRef.current = options.onTerminal;

  // retry 需要在最新快照上判断，用 ref 避免 useCallback 依赖抖动。
  const taskRef = useRef<ParseTaskOut | null>(task);
  taskRef.current = task;

  useEffect(() => {
    if (!taskId) {
      setTask(null);
      setPollError(null);
      setPolling(false);
      return;
    }

    let cancelled = false;
    let timer: number | undefined;

    setTask(null);
    setPollError(null);
    setPolling(true);

    const poll = async (): Promise<void> => {
      let snapshot: ParseTaskOut;
      try {
        snapshot = await getParseTask(taskId);
      } catch (error) {
        if (cancelled) return;
        setPollError(asApiError(error));
        setPolling(false);
        return;
      }
      if (cancelled) return;

      setTask(snapshot);
      setPollError(null);
      if (isTerminalTaskStatus(snapshot.status)) {
        setPolling(false);
        onTerminalRef.current?.(snapshot);
        return;
      }

      timer = window.setTimeout(() => {
        void poll();
      }, PARSE_POLL_INTERVAL_MS);
    };

    void poll();

    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [taskId, nonce]);

  const resume = useCallback((): void => {
    setPollError(null);
    setNonce((current) => current + 1);
  }, []);

  const retry = useCallback(async (): Promise<void> => {
    const current = taskRef.current;
    if (!current || retrying) return;
    setRetrying(true);
    try {
      const snapshot = await retryParseTask(current.id);
      setTask(snapshot);
      setPollError(null);
      // 任务 id 不变，用 nonce 强制 effect 重新开始轮询。
      setNonce((value) => value + 1);
    } catch (error) {
      setPollError(asApiError(error));
    } finally {
      setRetrying(false);
    }
  }, [retrying]);

  return { task, pollError, polling, retrying, resume, retry };
}