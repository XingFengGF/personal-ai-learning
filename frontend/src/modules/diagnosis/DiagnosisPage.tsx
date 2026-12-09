import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import type { ApiError } from '../../kernel/api/client';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import { asApiError, createDiagnosisSession, getDiagnosisSession } from './api';
import {
  budgetOf,
  errorMessage,
  formatDateTime,
  progressOf,
  sessionStatusLabel,
  stopReasonLabel,
} from './format';
import { readLastSessionId, forgetLastSessionId, rememberLastSessionId } from './storage';
import './diagnosis.css';

/**
 * ``/diagnosis``：诊断入口。
 *
 * - 说明 + 「开始诊断」（``POST /diagnosis/sessions``，成功后跳到会话页）；
 * - 「继续上次诊断」：本地只存了最后一次 session_id，进来时用
 *   ``GET /diagnosis/sessions/{id}`` 校验它是否还打得开（404/403 就降级成提示）；
 * - 「用会话 ID 打开」：手动输入 UUID 的兜底入口（后端没有「列出会话」路由）。
 */
export default function DiagnosisPage(): ReactElement {
  const navigate = useNavigate();
  const toast = useToast();

  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<ApiError | null>(null);

  const [lastId, setLastId] = useState<string | null>(() => {
    const stored = readLastSessionId();
    return stored !== null && isUuid(stored) ? stored : null;
  });
  const lastSession = useAsyncData(() => getDiagnosisSession(lastId ?? ''), [lastId], {
    enabled: lastId !== null,
  });

  const [manualId, setManualId] = useState('');
  const [manualError, setManualError] = useState<string | null>(null);

  const last = lastSession.data;
  const lastGone =
    lastSession.error !== null &&
    (lastSession.error.status === 404 ||
      lastSession.error.status === 403 ||
      lastSession.error.status === 401);

  async function handleStart(): Promise<void> {
    if (starting) return;
    setStarting(true);
    setStartError(null);
    try {
      const session = await createDiagnosisSession(null);
      rememberLastSessionId(session.session_id);
      setLastId(session.session_id);
      toast.success(`诊断已开始，共 ${budgetOf(session.question_budget)} 题。`);
      navigate(`/diagnosis/${session.session_id}`);
    } catch (error) {
      const apiError = asApiError(error);
      setStartError(apiError);
      toast.error(errorMessage(apiError));
    } finally {
      setStarting(false);
    }
  }

  function handleOpenById(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const value = manualId.trim();
    if (!isUuid(value)) {
      setManualError(
        'session_id 必须是 UUID（8-4-4-4-12），例如 3f1c2a9e-1b7d-4c3e-9a55-0d6f8b2c7e41。',
      );
      return;
    }
    setManualError(null);
    navigate(`/diagnosis/${value}`);
  }

  function handleForgetLast(): void {
    forgetLastSessionId();
    setLastId(null);
    lastSession.reload();
  }

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">诊断</h1>
          <p className="page__subtitle">
            用一组题快速摸清「哪些知识点大概率会 / 大概率不会」。结论只给三档粗分类，
            不换算成掌握百分比。
          </p>
        </div>
        <div className="row">
          <Link to="/practice" className="btn btn--ghost">
            去练习
          </Link>
          <Link to="/questions/wrongbook" className="btn btn--ghost">
            错题本
          </Link>
        </div>
      </header>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">诊断说明</h2>
          <span className="muted mono">/api/v1/diagnosis</span>
        </div>
        <ul className="dx-points">
          <li>
            一次诊断最多 <strong>20 题</strong>（后端 <code>question_budget</code>，可由空间配置覆盖）。
            答完、满足停诊规则（可信区间收窄 / 连续预测命中 / 时长到点）或你手动停止，都会结束。
          </li>
          <li>
            每题只需要你自评「做对 / 做错」：后端只回传题干，对错由你自己判定后提交。
            作答只落 E1 / L0 证据，不会污染已经有的练习证据。
          </li>
          <li>
            结论按知识点给三档：<span className="badge badge--emerald">大概率会</span>{' '}
            <span className="badge badge--amber">大概率不会</span>{' '}
            <span className="badge badge--slate">说不准</span>。
            证据不足时结论会标记 <code>provisional=true</code>（暂定）。
          </li>
          <li>
            同一空间同时最多 <strong>3 个</strong>进行中的诊断会话（后端可配置）；超出会返回 409。
          </li>
        </ul>

        {startError ? (
          <div className="notice notice--danger" role="alert">
            <strong>创建诊断会话失败</strong>
            <span>
              {startError.message}
              {startError.code ? <code className="dx-code">{startError.code}</code> : null}
              {startError.requestId ? (
                <span className="muted"> · req {startError.requestId}</span>
              ) : null}
            </span>
            <span className="muted">
              常见原因：未登录 / 未选择空间（401、403）、并行会话数已满（409）、后端未启动（网络错误）。
            </span>
          </div>
        ) : null}

        <div className="row">
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => {
              void handleStart();
            }}
            disabled={starting}
          >
            {starting ? '创建会话中…' : '开始诊断'}
          </button>
          <span className="muted">
            POST /diagnosis/sessions · 创建后进入逐题页，进度与结论按会话保存。
          </span>
        </div>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">继续上次诊断</h2>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={lastSession.reload}
            disabled={lastSession.loading || lastId === null}
          >
            刷新
          </button>
        </div>

        {lastId === null ? (
          <EmptyState
            compact
            glyph="🧭"
            title="还没有打开过的诊断"
            description="点了「开始诊断」后，这里会记住最近一次会话，方便你关掉页面再回来接着答。该记录仅保存在本机，换设备或清除浏览器数据后会丢失（后端暂不提供会话列表）。"
          />
        ) : null}

        {lastSession.loading && lastSession.data === null ? (
          <LoadingBlock label="正在检查上次会话…" />
        ) : null}

        {!lastSession.loading && lastSession.error !== null && lastGone ? (
          <div className="notice notice--warn" role="status">
            <strong>上次会话已不可用</strong>
            <span>
              会话 {lastId ? `${lastId.slice(0, 8)}…` : ''} 已经打不开了（
              {lastSession.error.status === 404
                ? '不存在'
                : lastSession.error.status === 401
                  ? '登录已失效'
                  : '没有权限'}
              ）。
            </span>
            <span className="muted">{lastSession.error.displayMessage}</span>
            <div className="row">
              <button type="button" className="btn btn--ghost btn--sm" onClick={handleForgetLast}>
                清除这条记录
              </button>
            </div>
          </div>
        ) : null}

        {!lastSession.loading && lastSession.error !== null && !lastGone ? (
          <ErrorState
            error={lastSession.error}
            title="上次会话读取失败"
            onRetry={lastSession.reload}
            hint="GET /diagnosis/sessions/{id} 需要登录且属于当前空间；网络错误可以重试。"
          />
        ) : null}

        {last !== null ? (
          <div className="dx-last">
            <div className="dx-last__main">
              <div className="row">
                <span
                  className={`badge ${
                    last.status === 'active' ? 'badge--violet' : 'badge--slate'
                  }`}
                >
                  {sessionStatusLabel(last.status)}
                </span>
                <span className="badge badge--outline">{last.stage_tag}</span>
                <span className="muted">
                  进度 {last.asked_count} / {budgetOf(last.question_budget)} 题 ·{' '}
                  {progressOf(last.asked_count, budgetOf(last.question_budget)).toFixed(0)}%
                </span>
              </div>
              <div className="mastery-bar" aria-hidden="true">
                <span
                  className="mastery-bar__fill"
                  style={{
                    width: `${progressOf(last.asked_count, budgetOf(last.question_budget))}%`,
                  }}
                />
              </div>
              <p className="muted">
                开始于 {formatDateTime(last.started_at)}
                {last.stopped_reason ? ` · 结束原因：${stopReasonLabel(last.stopped_reason)}` : ''}
              </p>
            </div>
            <Link to={`/diagnosis/${last.session_id}`} className="btn btn--primary btn--sm">
              {last.status === 'active' ? '继续答题' : '查看结论'}
            </Link>
          </div>
        ) : null}
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">用会话 ID 打开</h2>
          <span className="muted">GET /diagnosis/sessions/{'{session_id}'}</span>
        </div>
        <form className="dx-open" onSubmit={handleOpenById}>
          <div className="field">
            <label htmlFor="dx-session-id">session_id（UUID）</label>
            <input
              id="dx-session-id"
              className="input mono"
              value={manualId}
              placeholder="3f1c2a9e-1b7d-4c3e-9a55-0d6f8b2c7e41"
              onChange={(event) => {
                setManualId(event.target.value);
                if (manualError) setManualError(null);
              }}
              aria-invalid={manualError !== null}
            />
          </div>
          <button type="submit" className="btn btn--ghost">
            打开会话
          </button>
        </form>
        {manualError ? (
          <p className="field__error" role="alert">
            {manualError}
          </p>
        ) : null}
      </section>
    </div>
  );
}