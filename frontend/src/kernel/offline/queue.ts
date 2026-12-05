/**
 * 离线作答队列（IndexedDB）。
 *
 * 设计要点：
 * - 库 ``dsh-offline`` / store ``attempts``，**主键就是 ``client_attempt_id``**。
 *   后端 ``attempts`` 的唯一约束是 ``UNIQUE(space_id, user_id, client_attempt_id)``，
 *   所以主键选 ``client_attempt_id`` 让「本机重复入队」与「服务端幂等」用同一把钥匙：
 *   离线提交时生成的 id 会原样重放，服务端命中幂等返回原事件（``metadata.from_cache``），
 *   前端重放成功即删除本地记录 —— 不会重复计分。
 * - 记录结构（见 :interface:`QueuedAttempt`）：
 *   ``{ client_attempt_id, payload, enqueued_at, last_attempt_at, last_error, attempts, blocked, space_id, user_id }``。
 *   ``payload`` 保留完整提交体（含当前后端还不接受的 ``expected_duration_ms``），
 *   重放时由调用方做 422 字段级兼容，契约补齐后无需迁移数据。
 * - 重放（:func:`flush`）串行、单飞：同一时刻只允许一个 flush 在跑（模块级 promise 去重），
 *   按 ``enqueued_at`` 升序逐条 ``POST /attempts``，更符合「先作先记」。
 *   成功即删；失败保留并记 ``last_error`` / ``attempts``。**4xx 非暂时性错误**
 *   （401/403/404/422 等）标记 ``blocked``，不再自动重放但**不删除**（证据不能悄悄丢），
 *   由 UI 提示人工处理；``status === 0``（网络/超时）、5xx、408、429 继续自动重试。
 * - 跨 space 防护：记录里存入队时的 ``space_id``，flush 时与当前 space 不一致就跳过，
 *   避免把 A 空间的作答重放到 B 空间（幂等约束里含 space_id，重放会变成新证据）。
 * - 读操作全部容错：IndexedDB 被禁用（隐私模式 / 老内核）时 ``supported === false``，
 *   调用方据此提示「本次无法离线保存」，而不是静默丢失。
 */
import { ApiError } from '../api/client';
import type { AttemptCreatePayload } from '../api/types';

/** 库名固定为 ``dsh-offline``（验收依赖此名）。 */
export const OFFLINE_DB_NAME = 'dsh-offline';
export const OFFLINE_DB_VERSION = 1;
export const ATTEMPTS_STORE = 'attempts';
export const ATTEMPTS_ENQUEUED_INDEX = 'by_enqueued_at';

/** 入队的提交体。``expected_duration_ms`` 暂时不在 kernel 类型里（见 ``AttemptCreatePayload``）。 */
export type QueuedAttemptPayload = AttemptCreatePayload & {
  /** 后端 ``AttemptCreate`` 是 ``extra="forbid"``：重放时按 422 字段级错误剥离。 */
  expected_duration_ms?: number;
};

/** 一条待同步作答。 */
export interface QueuedAttempt {
  /** 主键 + 幂等键。 */
  client_attempt_id: string;
  /** 完整提交体，原样重放。 */
  payload: QueuedAttemptPayload;
  /** 入队时间（毫秒时间戳），同时用于排序与索引。 */
  enqueued_at: number;
  /** 最近一次重放时间；从未重放为 ``null``。 */
  last_attempt_at: number | null;
  /** 最近一次失败原因（``ApiError.displayMessage``），供 UI 展示。 */
  last_error: string | null;
  /** 已尝试重放次数。 */
  attempts: number;
  /** 服务端明确拒绝（4xx，非 408/429）后置 true：不再自动重放，但保留证据。 */
  blocked: boolean;
  /** 入队时的 space 上下文；重放到别的 space 会被跳过。 */
  space_id: string | null;
  /** 入队时的用户；避免同一浏览器换账号后把前一个账号的作答重放到新账号。 */
  user_id: string | null;
}

/** 队列快照：给 ``useSyncExternalStore`` 用的稳定引用（只在数值变化时替换）。 */
export interface OfflineQueueSnapshot {
  /** 全部待同步条数（含 blocked）。 */
  pending: number;
  /** 其中被服务端拒绝、需人工处理的条数。 */
  blocked: number;
  /** 当前环境是否支持 IndexedDB。 */
  supported: boolean;
}

/** 队列自身错误（IDB 不可用 / 读写失败 / 缺少幂等键）。 */
export class OfflineQueueError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'OfflineQueueError';
    Object.setPrototypeOf(this, OfflineQueueError.prototype);
  }
}

export interface EnqueueOptions {
  /** 当前 space；用于防止跨空间重放。 */
  spaceId?: string | null;
  /** 当前用户；用于防止同一浏览器换账号后串号重放。 */
  userId?: string | null;
  /** 测试用：覆盖入队时间。 */
  now?: number;
}

export interface FlushOptions {
  /** 当前 space；给了就只重放同 space（或未记录 space）的记录。 */
  spaceId?: string | null;
  /** 当前用户；给了就只重放同用户（或未记录用户）的记录。 */
  userId?: string | null;
  /** 自定义「是否可重试」判定，默认见 :func:`isRetryableError`。 */
  shouldRetry?: (error: unknown) => boolean;
  /**
   * 是否连 ``blocked`` 记录一起重放。自动同步传 false（避免反复撞 4xx），
   * 用户在状态条上手动点「立即同步」传 true（修好登录/改完数据后可以再试一次）。
   */
  includeBlocked?: boolean;
}

export interface FlushResult {
  /** 本轮实际尝试重放的条数（跳过的空间不计数）。 */
  attempted: number;
  /** 重放成功并已从队列删除的条数。 */
  synced: number;
  /** 重放失败、仍保留的条数。 */
  failed: number;
  /** 因 space 不一致而跳过的条数。 */
  skipped: number;
  /** 本轮结束时的待同步总数。 */
  pending: number;
  /** 失败摘要（最多保留前若干条，便于 UI 展示）。 */
  errors: string[];
}

// ------------------------------------------------------------- 支持性 / 错误判定

/** 隐私模式、老内核或 SSR 下可能没有 IndexedDB。 */
export function isOfflineQueueSupported(): boolean {
  return typeof indexedDB !== 'undefined' && indexedDB !== null;
}

/** ``ApiError.status === 0`` 是统一客户端的网络层失败（含超时、刷新不可用）。 */
export function isOfflineError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 0;
}

/**
 * 是否值得自动重试：
 * - ``status === 0``：断网 / 超时 / 网关不通 → 重试；
 * - 408 / 429：暂时性 → 重试；
 * - 5xx：服务端暂时不可用 → 重试；
 * - 其余 4xx（401/403/404/409/422…）：重试也不会变，标记 blocked；
 * - 非 ``ApiError``（IDB / JSON 等本地异常）：按可重试处理，下次再试。
 */
export function isRetryableError(error: unknown): boolean {
  if (error instanceof ApiError) {
    if (error.status === 0) return true;
    if (error.status === 408 || error.status === 429) return true;
    return error.status >= 500;
  }
  return true;
}

function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.displayMessage;
  if (error instanceof Error && error.message) return error.message;
  return String(error);
}

// ------------------------------------------------------------------ IDB 基础

let databasePromise: Promise<IDBDatabase> | null = null;

function openDatabase(): Promise<IDBDatabase> {
  if (!isOfflineQueueSupported()) {
    return Promise.reject(
      new OfflineQueueError('当前浏览器不支持 IndexedDB，作答无法离线保存'),
    );
  }
  if (databasePromise) return databasePromise;

  databasePromise = new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(OFFLINE_DB_NAME, OFFLINE_DB_VERSION);

    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(ATTEMPTS_STORE)) {
        const store = database.createObjectStore(ATTEMPTS_STORE, {
          keyPath: 'client_attempt_id',
        });
        store.createIndex(ATTEMPTS_ENQUEUED_INDEX, 'enqueued_at', { unique: false });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => {
      databasePromise = null;
      reject(
        new OfflineQueueError(
          `打开离线数据库失败：${request.error?.message ?? '未知错误'}`,
        ),
      );
    };
    request.onblocked = () => {
      databasePromise = null;
      reject(new OfflineQueueError('离线数据库被其他标签页阻塞，请关闭其他页面后重试'));
    };
  });

  return databasePromise;
}

function requestToPromise<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () =>
      reject(new OfflineQueueError(`离线队列读写失败：${request.error?.message ?? '未知错误'}`));
  });
}

function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () =>
      reject(
        new OfflineQueueError(
          `离线队列事务失败：${transaction.error?.message ?? '未知错误'}`,
        ),
      );
    transaction.onabort = () =>
      reject(new OfflineQueueError('离线队列事务被中断（可能存储空间不足）'));
  });
}

// --------------------------------------------------------------- 快照订阅

const listeners = new Set<() => void>();

let snapshot: OfflineQueueSnapshot = {
  pending: 0,
  blocked: 0,
  supported: isOfflineQueueSupported(),
};

function emitSnapshot(next: OfflineQueueSnapshot): void {
  if (
    next.pending === snapshot.pending &&
    next.blocked === snapshot.blocked &&
    next.supported === snapshot.supported
  ) {
    return;
  }
  snapshot = next;
  for (const listener of listeners) listener();
}

/** ``useSyncExternalStore`` 的 getSnapshot：引用稳定，仅在数值变化时替换。 */
export function getQueueSnapshot(): OfflineQueueSnapshot {
  return snapshot;
}

/** 订阅待同步条数变化；返回取消订阅函数。 */
export function subscribeQueue(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** 重新统计待同步条数并广播（入队 / 删除 / 重放后调用）。 */
export async function refreshPendingCount(): Promise<OfflineQueueSnapshot> {
  if (!snapshot.supported) return snapshot;
  try {
    const database = await openDatabase();
    const transaction = database.transaction(ATTEMPTS_STORE, 'readonly');
    const store = transaction.objectStore(ATTEMPTS_STORE);
    const records = await requestToPromise<QueuedAttempt[]>(
      store.getAll() as IDBRequest<QueuedAttempt[]>,
    );
    emitSnapshot({
      pending: records.length,
      blocked: records.filter((record) => record.blocked === true).length,
      supported: true,
    });
  } catch {
    // 读失败不改变 UI 现状：保留上一次的计数，避免闪烁成 0。
  }
  return snapshot;
}

// ------------------------------------------------------------------- 入队

/**
 * 把一次作答放进离线队列。
 *
 * ``payload.client_attempt_id`` 必填且作为主键：重复入队（例如用户在同一答案上点两次）
 * 只会覆盖同一条记录，不会产生两条待同步。
 */
export async function enqueueAttempt(
  payload: QueuedAttemptPayload,
  options: EnqueueOptions = {},
): Promise<QueuedAttempt> {
  const clientAttemptId = typeof payload.client_attempt_id === 'string' ? payload.client_attempt_id.trim() : '';
  if (!clientAttemptId) {
    throw new OfflineQueueError('作答缺少 client_attempt_id（幂等键），无法离线保存');
  }

  const record: QueuedAttempt = {
    client_attempt_id: clientAttemptId,
    payload: { ...payload, client_attempt_id: clientAttemptId },
    enqueued_at: options.now ?? Date.now(),
    last_attempt_at: null,
    last_error: null,
    attempts: 0,
    blocked: false,
    space_id: options.spaceId ?? null,
    user_id: options.userId ?? null,
  };

  const database = await openDatabase();
  const transaction = database.transaction(ATTEMPTS_STORE, 'readwrite');
  transaction.objectStore(ATTEMPTS_STORE).put(record);
  await transactionDone(transaction);
  await refreshPendingCount();
  return record;
}

// ------------------------------------------------------------------- 查询

/** 按入队时间升序列出全部待同步作答。 */
export async function listPending(): Promise<QueuedAttempt[]> {
  const database = await openDatabase();
  const transaction = database.transaction(ATTEMPTS_STORE, 'readonly');
  const store = transaction.objectStore(ATTEMPTS_STORE);
  const records = await requestToPromise<QueuedAttempt[]>(
    store.getAll() as IDBRequest<QueuedAttempt[]>,
  );
  return records.sort(
    (left, right) =>
      left.enqueued_at - right.enqueued_at ||
      left.client_attempt_id.localeCompare(right.client_attempt_id),
  );
}

/** 待同步条数（IndexedDB 不可用或读失败时为 0）。 */
export async function countPending(): Promise<number> {
  if (!snapshot.supported) return 0;
  try {
    const database = await openDatabase();
    const transaction = database.transaction(ATTEMPTS_STORE, 'readonly');
    return await requestToPromise<number>(transaction.objectStore(ATTEMPTS_STORE).count());
  } catch {
    return 0;
  }
}

// ------------------------------------------------------------------- 删除

/** 重放成功（或用户主动撤销）后删除一条记录。 */
export async function removePending(clientAttemptId: string): Promise<void> {
  const database = await openDatabase();
  const transaction = database.transaction(ATTEMPTS_STORE, 'readwrite');
  transaction.objectStore(ATTEMPTS_STORE).delete(clientAttemptId);
  await transactionDone(transaction);
  await refreshPendingCount();
}

async function markFailed(
  clientAttemptId: string,
  message: string,
  retryable: boolean,
): Promise<void> {
  try {
    const database = await openDatabase();
    const transaction = database.transaction(ATTEMPTS_STORE, 'readwrite');
    const store = transaction.objectStore(ATTEMPTS_STORE);
    const record = await requestToPromise<QueuedAttempt | undefined>(
      store.get(clientAttemptId) as IDBRequest<QueuedAttempt | undefined>,
    );
    if (record) {
      store.put({
        ...record,
        attempts: record.attempts + 1,
        last_attempt_at: Date.now(),
        last_error: message,
        // 非暂时性错误：保留证据但不再自动重放，等人工处理。
        blocked: retryable ? record.blocked : true,
      } satisfies QueuedAttempt);
    }
    await transactionDone(transaction);
    await refreshPendingCount();
  } catch {
    // 记录失败原因本身失败不影响重放主流程。
  }
}

// ------------------------------------------------------------------- 重放

let flushInFlight: Promise<FlushResult> | null = null;

/**
 * 逐条重放待同步作答：``POST /attempts`` 成功即删除，失败保留（并显示待同步数）。
 *
 * 幂等由 ``client_attempt_id`` 保证：一次作答即使「请求已到服务端但响应丢失」，
 * 重放也会命中后端幂等，返回原事件而不是新证据。
 *
 * @param apiPost 实际发请求的函数（由调用方注入，便于复用 422 字段兼容逻辑与测试）。
 */
export function flush(
  apiPost: (payload: QueuedAttemptPayload) => Promise<unknown>,
  options: FlushOptions = {},
): Promise<FlushResult> {
  if (flushInFlight) return flushInFlight;
  const inFlight = performFlush(apiPost, options).finally(() => {
    if (flushInFlight === inFlight) flushInFlight = null;
  });
  flushInFlight = inFlight;
  return inFlight;
}

async function performFlush(
  apiPost: (payload: QueuedAttemptPayload) => Promise<unknown>,
  options: FlushOptions,
): Promise<FlushResult> {
  const result: FlushResult = {
    attempted: 0,
    synced: 0,
    failed: 0,
    skipped: 0,
    pending: 0,
    errors: [],
  };

  let records: QueuedAttempt[];
  try {
    records = await listPending();
  } catch (error) {
    result.errors.push(describeError(error));
    result.pending = await countPending();
    return result;
  }

  const targetSpace = options.spaceId ?? null;
  const targetUser = options.userId ?? null;
  const shouldRetry = options.shouldRetry ?? isRetryableError;

  for (const record of records) {
    // 已记录 space 且与当前 space 不一致：跳过，绝不把证据记到别的空间。
    if (targetSpace && record.space_id && record.space_id !== targetSpace) {
      result.skipped += 1;
      continue;
    }
    // 同一浏览器换账号：前一个账号的作答不能算到当前账号头上。
    if (targetUser && record.user_id && record.user_id !== targetUser) {
      result.skipped += 1;
      continue;
    }
    // 上一轮被服务端明确拒绝过的记录，自动同步时不再重放（手动「立即同步」会带上 includeBlocked）。
    if (record.blocked && options.includeBlocked !== true) {
      result.skipped += 1;
      continue;
    }

    result.attempted += 1;
    try {
      await apiPost(record.payload);
      await removePending(record.client_attempt_id);
      result.synced += 1;
    } catch (error) {
      const message = describeError(error);
      result.failed += 1;
      if (result.errors.length < 5) {
        result.errors.push(`${record.client_attempt_id.slice(0, 8)}…：${message}`);
      }
      await markFailed(record.client_attempt_id, message, shouldRetry(error));
    }
  }

  result.pending = await countPending();
  return result;
}