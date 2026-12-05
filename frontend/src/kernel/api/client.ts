/**
 * 统一 fetch 客户端。
 *
 * 约定：
 * - baseURL 来自 ``VITE_API_BASE_URL``，默认 ``/api/v1``（开发由 Vite proxy 转发）；
 * - 每次请求自动带 ``Authorization: Bearer <access>``；开发模式改带
 *   ``X-User-Id / X-Space-Id / X-Role`` 三个头（后端 ``dev_auth_enabled`` 时生效）；
 * - **已登录后的业务请求** 401 先尝试 refresh **一次**，成功后重放原请求；refresh 被后端拒绝
 *   才清会话 + 广播 + 抛错；网络 / 5xx 导致的刷新失败保留会话（断网不该被强制登出）；
 * - ``skipAuthRefresh`` 标记的请求（登录 / 注册等「会话建立端点」）401 直接当业务错误抛出
 *   （如 ``invalid_credentials``），**不**刷新、**不**清会话、**不**跳登录页；
 * - 后端错误信封 ``{error:{code,message,details,request_id}}`` 统一转成 ``ApiError``，
 *   其中 422 的 ``details.errors[]`` 会被摊平成 ``fieldIssues`` 供表单展示；
 * - 任何调用方都只拿到 ``ApiError``（网络异常、超时也被归一），便于 toast。
 */
import {
  getSession,
  isAccessTokenExpiring,
  notifyUnauthorized,
  setTokens,
} from './session';
import type { ApiErrorEnvelope, TokenPair } from './types';

const FALLBACK_BASE_URL = '/api/v1';
const DEFAULT_TIMEOUT_MS = 20_000;

function normalizeBaseUrl(raw: string | undefined): string {
  const value = (raw ?? '').trim();
  if (!value) return FALLBACK_BASE_URL;
  return value.endsWith('/') ? value.slice(0, -1) : value;
}

/** 例如 ``/api/v1``。所有请求路径都以 ``/`` 开头并拼在其后。 */
export const API_BASE_URL = normalizeBaseUrl(import.meta.env.VITE_API_BASE_URL);

export type QueryValue = string | number | boolean | null | undefined | ReadonlyArray<string | number>;

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  /** JSON 请求体。传 ``undefined`` 表示无 body。 */
  json?: unknown;
  query?: Record<string, QueryValue>;
  headers?: Record<string, string>;
  /** 0 表示不超时（谨慎使用）。 */
  timeoutMs?: number;
  /** 外部取消信号（例如组件卸载）。 */
  signal?: AbortSignal;
  /**
   * 该请求本身是「会话建立端点」（登录 / 注册等）或明确不需要会话刷新：
   * 401 视为业务错误直接抛出，不预刷新、不重放、不清会话、不广播 unauthorized。
   */
  skipAuthRefresh?: boolean;
}

/** 后端 422 ``details.errors[]`` 里的字段级错误。 */
export interface FieldIssue {
  /** Pydantic 的 ``loc``，例如 ``["body", "max_tokens"]``。 */
  loc: string[];
  message: string;
}

const LOCATION_PREFIXES = new Set(['body', 'path', 'query', 'header', 'cookie']);

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : null;
}

/** 从 ``details.errors[].loc/msg`` 抽出字段级错误；不是该结构时返回空数组。 */
function readFieldIssues(details: unknown): FieldIssue[] {
  const envelope = asRecord(details);
  const rawList = envelope?.['errors'];
  if (!Array.isArray(rawList)) return [];
  const issues: FieldIssue[] = [];
  for (const raw of rawList) {
    const item = asRecord(raw);
    if (!item) continue;
    const rawLoc = item['loc'];
    const loc = Array.isArray(rawLoc) ? rawLoc.map((part) => String(part)) : [];
    const message = readString(item, 'msg') ?? readString(item, 'message');
    if (!message) continue;
    issues.push({ loc, message });
  }
  return issues;
}

/**
 * 解析 ``Retry-After`` 头：既可能是秒数（``"30"``），也可能是 HTTP-date。
 * 返回**秒数**（HTTP-date 相对当前时间向上取整，最小 0）；无法解析返回 ``null``。
 */
function parseRetryAfter(value: string | null | undefined): number | null {
  const raw = (value ?? '').trim();
  if (!raw) return null;
  if (/^\d+$/.test(raw)) {
    const seconds = Number(raw);
    return Number.isFinite(seconds) ? seconds : null;
  }
  const at = Date.parse(raw);
  if (Number.isNaN(at)) return null;
  return Math.max(0, Math.ceil((at - Date.now()) / 1000));
}

/**
 * 从 ``error.details`` 里兜底取限流秒数：后端网关 / 中间件不一定带 ``Retry-After``，
 * 部分实现会把 ``retry_after`` 放进错误明细。
 */
function parseRetryAfterDetail(details: unknown): number | null {
  const envelope = asRecord(details);
  if (!envelope) return null;
  for (const key of ['retry_after', 'retry_after_seconds', 'retryAfter'] as const) {
    const raw = envelope[key];
    if (typeof raw === 'number' && Number.isFinite(raw) && raw >= 0) return raw;
    if (typeof raw === 'string') {
      const parsed = parseRetryAfter(raw);
      if (parsed !== null) return parsed;
    }
  }
  return null;
}

/** 把 ``loc`` 压成 ``max_tokens`` 这样的字段路径（去掉 body/path 之类的位置前缀）。 */
export function formatFieldLoc(loc: readonly string[]): string {
  const path = loc.filter((part) => !LOCATION_PREFIXES.has(part)).join('.');
  return path || 'body';
}

/** 归一化后的 API 错误。``status === 0`` 表示网络层失败（未拿到 HTTP 响应）。 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;
  /**
   * 限流等待秒数（HTTP 429 时）：优先取响应头 ``Retry-After``（秒数或 HTTP-date），
   * 其次取 ``error.details.retry_after``；都没有则为 ``null``。
   *
   * 只用于**提示**用户「请 N 秒后再试」，不驱动任何自动重试（避免重试风暴）。
   */
  readonly retryAfter: number | null;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: unknown;
    requestId?: string | null;
    retryAfter?: number | null;
  }) {
    super(params.message);
    this.name = 'ApiError';
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? null;
    this.requestId = params.requestId ?? null;
    this.retryAfter = params.retryAfter ?? null;
    // 让 instanceof 在编译到 ES5 时也正常（target ES2022 下是冗余但无害）。
    Object.setPrototypeOf(this, ApiError.prototype);
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isForbidden(): boolean {
    return this.status === 403;
  }

  /** 字段级校验错误（后端 ``validation_failed`` 的 ``details.errors[]``）。 */
  get fieldIssues(): FieldIssue[] {
    return readFieldIssues(this.details);
  }

  /** 把字段级错误拼成一行，例如 ``max_tokens: Input should be less than 100001``。 */
  get detailMessage(): string | null {
    const issues = this.fieldIssues;
    if (issues.length === 0) return null;
    return issues
      .map((issue) => `${formatFieldLoc(issue.loc)}: ${issue.message}`)
      .join('；');
  }

  /** 给 toast 用的一句话：``code`` 便于排障，``message`` 便于用户读，422 附带字段明细。 */
  get displayMessage(): string {
    if (this.status === 0) return this.message;
    const base = this.code ? `${this.message}（${this.code}）` : this.message;
    const detail = this.detailMessage;
    const composed = detail ? `${base}：${detail}` : base;
    const limit = this.rateLimitMessage;
    if (!limit) return composed;
    // 后端 message 自己已经说了「请 N 秒后再试」时不再重复追加。
    if (/请\s*\d+\s*秒/.test(composed)) return composed;
    const trimmed = composed.replace(/[。.\s]+$/, '');
    // 后端已经说了「请求过于频繁 / 限流」时只补等待时长，避免同一句话出现两次。
    const alreadySaysThrottled = /请求过于频繁|限流|too many requests/i.test(trimmed);
    return `${trimmed}；${alreadySaysThrottled ? this.retryWaitText : limit}`;
  }

  /** 「请 N 秒后再试。」/「请稍后再试。」——不含「请求过于频繁」前缀。 */
  get retryWaitText(): string {
    if (this.retryAfter !== null && this.retryAfter > 0) {
      return `请 ${this.retryAfter} 秒后再试。`;
    }
    return '请稍后再试。';
  }

  /**
   * 被限流（HTTP 429）时的中文提示，含 ``Retry-After`` 秒数；非 429 返回 ``null``。
   * 登录 / 提交作答等调用点可以直接用它做「请 N 秒后再试」的文案。
   */
  get rateLimitMessage(): string | null {
    if (this.status !== 429) return null;
    return `请求过于频繁，${this.retryWaitText}`;
  }
}

// ------------------------------------------------------------------ URL 拼接

function buildQuery(query: Record<string, QueryValue> | undefined): string {
  if (!query) return '';
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined) continue;
    if (Array.isArray(value)) {
      for (const item of value) search.append(key, String(item));
    } else {
      search.append(key, String(value));
    }
  }
  const serialized = search.toString();
  return serialized ? `?${serialized}` : '';
}

function buildUrl(path: string, query: Record<string, QueryValue> | undefined): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE_URL}${normalizedPath}${buildQuery(query)}`;
}

// --------------------------------------------------------------- 错误解析

function readString(record: Record<string, unknown>, key: string): string | null {
  const value = record[key];
  return typeof value === 'string' && value.trim() ? value : null;
}

async function toApiError(response: Response): Promise<ApiError> {
  let payload: ApiErrorEnvelope | null = null;
  try {
    const data: unknown = await response.json();
    if (typeof data === 'object' && data !== null) {
      const envelope = data as Record<string, unknown>;
      const error = envelope['error'];
      if (typeof error === 'object' && error !== null) {
        const record = error as Record<string, unknown>;
        payload = {
          error: {
            code: readString(record, 'code') ?? `http_${response.status}`,
            message: readString(record, 'message') ?? `请求失败（HTTP ${response.status}）`,
            details: record['details'] ?? null,
            request_id: readString(record, 'request_id') ?? undefined,
          },
        };
      }
    }
  } catch {
    // 非 JSON 响应（网关 HTML 错误页等）：保留状态码即可。
  }

  const envelope = payload?.error;
  // 429 的等待秒数：响应头优先，其次错误明细里的 retry_after。
  const retryAfter =
    parseRetryAfter(response.headers.get('Retry-After')) ??
    parseRetryAfterDetail(envelope?.details);
  return new ApiError({
    status: response.status,
    code: envelope?.code ?? `http_${response.status}`,
    message: envelope?.message ?? `请求失败（HTTP ${response.status} ${response.statusText}）`,
    details: envelope?.details ?? null,
    requestId: envelope?.request_id ?? response.headers.get('X-Request-Id'),
    retryAfter,
  });
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  );
}

function networkError(error: unknown): ApiError {
  if (isAbortError(error)) {
    return new ApiError({
      status: 0,
      code: 'timeout',
      message: '请求超时，请稍后重试（后端可能未启动或响应过慢）。',
    });
  }
  return new ApiError({
    status: 0,
    code: 'network_error',
    message: '网络请求失败，请确认后端已启动（默认 http://127.0.0.1:8000）。',
  });
}

// ------------------------------------------------------------------- 刷新

/**
 * 刷新结果：
 * - ``refreshed``：拿到新 token；
 * - ``expired``：refresh token 被后端拒绝（4xx），会话确实失效；
 * - ``network``：网络异常或服务端 5xx，会话可能仍有效，**不得**清会话；
 * - ``skipped``：没有 refresh token（例如开发头会话）。
 */
type RefreshOutcome = 'refreshed' | 'expired' | 'network' | 'skipped';

let refreshInFlight: Promise<RefreshOutcome> | null = null;

async function performRefresh(refreshToken: string): Promise<RefreshOutcome> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/identity/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  } catch {
    // 断网 / 被拦截：保留会话，让用户重试，而不是直接登出。
    return 'network';
  }
  if (!response.ok) {
    // 4xx（401/403/422 等）= refresh token 已被后端拒绝；5xx / 408 / 429 = 暂时性故障，
    // 不能据此清会话（否则一次网关抖动就把用户登出了）。
    return response.status >= 500 || response.status === 408 || response.status === 429
      ? 'network'
      : 'expired';
  }
  try {
    const data: unknown = await response.json();
    if (typeof data !== 'object' || data === null) return 'network';
    const record = data as Record<string, unknown>;
    const accessToken = readString(record, 'access_token');
    const nextRefresh = readString(record, 'refresh_token');
    if (!accessToken || !nextRefresh) return 'network';
    const expiresIn = typeof record['expires_in'] === 'number' ? record['expires_in'] : 0;
    const tokens: TokenPair = {
      access_token: accessToken,
      refresh_token: nextRefresh,
      token_type: readString(record, 'token_type') ?? 'bearer',
      expires_in: expiresIn,
    };
    setTokens(tokens);
    return 'refreshed';
  } catch {
    return 'network';
  }
}

/** 同一时刻只允许一个 refresh 在飞，其他请求共享结果。 */
async function refreshSession(): Promise<RefreshOutcome> {
  const session = getSession();
  if (!session?.refreshToken) return 'skipped';
  const token = session.refreshToken;
  if (!refreshInFlight) {
    refreshInFlight = performRefresh(token).finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

// ------------------------------------------------------------------- 主流程

interface SendOptions extends RequestOptions {
  /** 是否已经因为 401 重放过一次（防死循环）。 */
  retried?: boolean;
}

function buildHeaders(options: RequestOptions, hasJsonBody: boolean): Headers {
  const headers = new Headers(options.headers ?? {});
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (hasJsonBody && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const session = getSession();
  if (session?.accessToken) {
    headers.set('Authorization', `Bearer ${session.accessToken}`);
  } else if (session?.dev) {
    headers.set('X-User-Id', session.dev.userId);
    if (session.dev.spaceId) headers.set('X-Space-Id', session.dev.spaceId);
    if (session.dev.role) headers.set('X-Role', session.dev.role);
  }
  return headers;
}

async function send<T>(path: string, options: SendOptions): Promise<T> {
  const hasJsonBody = options.json !== undefined;
  // 登录 / 注册这类「会话建立端点」：401 是业务错误（密码错、账号未激活），
  // 既不该预刷新，也不该广播 unauthorized（那会误清会话并跳登录页）。
  const skipAuthRefresh = options.skipAuthRefresh === true;

  // 先处理「令牌即将过期」：必须在组装 header **之前**刷新，
  // 否则会拿着旧 access token 发一次注定 401 的请求。
  const session = getSession();
  if (!skipAuthRefresh && session && isAccessTokenExpiring(session) && !options.retried) {
    const outcome = await refreshSession();
    if (outcome === 'network' && !session.dev) {
      // 暂时性故障：保留会话，让调用方提示重试。
      throw new ApiError({
        status: 0,
        code: 'session_refresh_unavailable',
        message: '会话刷新失败（网络或服务端异常），请稍后重试。',
      });
    }
    if (outcome !== 'refreshed' && !session.dev) {
      notifyUnauthorized();
      throw new ApiError({
        status: 401,
        code: 'session_expired',
        message: '登录已过期，请重新登录。',
      });
    }
  }

  const headers = buildHeaders(options, hasJsonBody);

  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const timer =
    timeoutMs > 0 ? window.setTimeout(() => controller.abort(), timeoutMs) : undefined;

  const abortFromCaller = (): void => controller.abort();
  if (options.signal) {
    if (options.signal.aborted) controller.abort();
    else options.signal.addEventListener('abort', abortFromCaller, { once: true });
  }

  try {
    const response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? 'GET',
      headers,
      body: hasJsonBody ? JSON.stringify(options.json) : undefined,
      signal: controller.signal,
      credentials: 'same-origin',
    });

    if (response.status === 401 && !skipAuthRefresh && !options.retried) {
      const canRefresh = Boolean(getSession()?.refreshToken);
      if (canRefresh) {
        const outcome = await refreshSession();
        if (outcome === 'refreshed') {
          return send<T>(path, { ...options, retried: true });
        }
        if (outcome === 'network') {
          // 断网 / 网关 5xx：会话可能仍然有效，保留 localStorage 并提示重试，
          // 不广播 unauthorized（避免「断网 = 被登出」）。
          throw new ApiError({
            status: 0,
            code: 'session_refresh_unavailable',
            message: '会话刷新失败（网络或服务端异常），请稍后重试。',
          });
        }
      }
      // 只有「已登录后的业务请求」走到这里才登出：refresh 被后端拒绝（或根本没有
      // refresh token），说明会话确实失效。
      notifyUnauthorized();
      throw await toApiError(response);
    }

    if (!response.ok) throw await toApiError(response);

    if (response.status === 204) return undefined as T;
    const data: unknown = await response.json();
    return data as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw networkError(error);
  } finally {
    if (timer !== undefined) window.clearTimeout(timer);
    if (options.signal) options.signal.removeEventListener('abort', abortFromCaller);
  }
}

export function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return send<T>(path, options);
}

export const api = {
  get<T>(path: string, options: Omit<RequestOptions, 'method' | 'json'> = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'GET' });
  },
  post<T>(path: string, json?: unknown, options: Omit<RequestOptions, 'method' | 'json'> = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'POST', json });
  },
};