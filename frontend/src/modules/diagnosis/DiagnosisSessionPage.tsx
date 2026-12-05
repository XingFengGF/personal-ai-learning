import { useEffect, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import type { ApiError } from '../../kernel/api/client';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { knowledgeLabel, useKnowledgeNames } from '../../kernel/hooks/useKnowledgeNames';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import {
  answerQuestion,
  asApiError,
  createDiagnosisSession,
  getDiagnosisSession,
  getDiagnosisVerdict,
  getNextQuestion,
  stopDiagnosisSession,
} from './api';
import type {
  DiagnosisQuestion,
  DiagnosisSession,
  DiagnosisVerdict,
  DiagnosisVerdictEntry,
} from './api';
import {
  budgetOf,
  difficultyLabel,
  errorMessage,
  formatDateTime,
  levelMeta,
  progressOf,
  qualityTags,
  questionTypeLabel,
  sessionStatusLabel,
  stopReasonLabel,
  uncertaintyLabel,
} from './format';
import { rememberLastSessionId } from './storage';
import './diagnosis.css';

/** 单题时长上限：页面挂着没动时不要把 ``duration_ms`` 撑成几小时。 */
const MAX_DURATION_MS = 10 * 60 * 1000;

interface LiveSession {
  sessionId: string;
  session: DiagnosisSession;
}

interface LoadedQuestion {
  sessionId: string;
  question: DiagnosisQuestion;
  /** 本题出现时刻，作答时用来算 ``duration_ms``。 */
  shownAt: number;
}

interface QuestionFailure {
  sessionId: string;
  error: ApiError;
}

// ------------------------------------------------------------------ 子组件

function PageFrame({ children }: { children: ReactNode }): ReactElement {
  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">诊断会话</h1>
          <p className="page__subtitle">
            逐题自评「做对 / 做错」，进度与结论都由后端会话维护；随时可以停止并看结论。
          </p>
        </div>
        <Link to="/diagnosis" className="btn btn--ghost">
          ← 诊断首页
        </Link>
      </header>
      {children}
    </div>
  );
}

interface QuestionPanelProps {
  question: DiagnosisQuestion;
  names: ReadonlyMap<string, string>;
  submitting: boolean;
  answerError: ApiError | null;
  onAnswer: (isCorrect: boolean) => void;
}

function QuestionPanel({
  question,
  names,
  submitting,
  answerError,
  onAnswer,
}: QuestionPanelProps): ReactElement {
  const difficulty = difficultyLabel(question.difficulty);
  const predicted = Number.isFinite(question.predicted_probability)
    ? Math.round(Math.min(1, Math.max(0, question.predicted_probability)) * 100)
    : null;

  return (
    <div className="dx-question">
      <div className="row">
        <span className="badge badge--violet">{questionTypeLabel(question.question_type)}</span>
        {difficulty ? <span className="badge badge--outline">{difficulty}</span> : null}
        <span className="badge badge--outline">
          知识点 {question.knowledge_point_ids.length} 个
        </span>
        {predicted !== null ? (
          <span className="muted">模型预测通过率 {predicted}%</span>
        ) : null}
      </div>

      <p className="dx-question__stem">{question.stem}</p>

      {question.knowledge_point_ids.length > 0 ? (
        <ul className="dx-kp-list" aria-label="本题知识点">
          {question.knowledge_point_ids.map((knowledgePointId) => (
            <li key={knowledgePointId} className="badge badge--sky">
              {knowledgeLabel(names, knowledgePointId)}
            </li>
          ))}
        </ul>
      ) : null}

      <p className="muted dx-question__hint">
        后端只回传题干（不含选项与答案）：请按你实际作答的结果自评。诊断作答只落 E1 / L0 证据。
      </p>

      {answerError ? (
        <div className="notice notice--danger" role="alert">
          <strong>本题提交失败</strong>
          <span>
            {answerError.message}
            {answerError.code ? <code className="dx-code">{answerError.code}</code> : null}
          </span>
          <span className="muted">
            409 通常是会话已经结束或该题已作答过；刷新会话状态后再试。
          </span>
        </div>
      ) : null}

      <div className="row">
        <button
          type="button"
          className="btn btn--primary"
          disabled={submitting}
          onClick={() => onAnswer(true)}
        >
          {submitting ? '提交中…' : '做对了'}
        </button>
        <button
          type="button"
          className="btn btn--danger"
          disabled={submitting}
          onClick={() => onAnswer(false)}
        >
          {submitting ? '提交中…' : '做错了'}
        </button>
        <span className="muted">提交后立即返回下一题；答满预算会自动结束。</span>
      </div>
    </div>
  );
}

interface VerdictPanelProps {
  session: DiagnosisSession;
  names: ReadonlyMap<string, string>;
  restarting: boolean;
  onRestart: () => void;
}

function VerdictList({
  entries,
  names,
}: {
  entries: DiagnosisVerdictEntry[];
  names: ReadonlyMap<string, string>;
}): ReactElement {
  return (
    <ul className="dx-verdict-list">
      {entries.map((entry) => {
        const meta = levelMeta(entry.level);
        const tags = qualityTags(entry);
        return (
          <li key={entry.knowledge_point_id} className="dx-verdict">
            <div className="dx-verdict__head">
              <span className="dx-verdict__name">
                {knowledgeLabel(names, entry.knowledge_point_id)}
              </span>
              <span className={`badge badge--${meta.tone}`}>{meta.label}</span>
              {tags.map((tag) => (
                <span key={tag} className="badge badge--outline badge--sm">
                  {tag}
                </span>
              ))}
            </div>
            <p className="muted dx-verdict__hint">{meta.hint}</p>
            <p className="dx-verdict__meta">
              {uncertaintyLabel(entry.uncertainty)} · 后端只给三档粗分类，不换算成百分比
            </p>
          </li>
        );
      })}
    </ul>
  );
}

function VerdictPanel({
  session,
  names,
  restarting,
  onRestart,
}: VerdictPanelProps): ReactElement {
  const verdict = useAsyncData(
    () => getDiagnosisVerdict(session.session_id),
    [session.session_id],
  );
  const data: DiagnosisVerdict | null = verdict.data;
  const entries = data?.entries ?? [];
  const provisional = Boolean(data?.provisional || session.provisional);
  const stopReason = data?.stopped_reason ?? session.stopped_reason;
  const budget = budgetOf(session.question_budget);

  return (
    <>
      <section className="card">
        <div className="card__header">
          <h2 className="card__title">本次结论</h2>
          <span className="muted mono">GET /diagnosis/sessions/{'{id}'}/verdict</span>
        </div>

        <div className="dx-summary">
          <div className="dx-summary__item">
            <span className="dx-summary__label">状态</span>
            <span className={`badge ${session.status === 'active' ? 'badge--violet' : 'badge--slate'}`}>
              {sessionStatusLabel(session.status)}
            </span>
          </div>
          <div className="dx-summary__item">
            <span className="dx-summary__label">题量</span>
            <strong>
              {session.asked_count} / {budget}
            </strong>
          </div>
          <div className="dx-summary__item">
            <span className="dx-summary__label">开始</span>
            <span>{formatDateTime(session.started_at)}</span>
          </div>
          <div className="dx-summary__item">
            <span className="dx-summary__label">结束</span>
            <span>{session.ended_at ? formatDateTime(session.ended_at) : '未结束'}</span>
          </div>
          <div className="dx-summary__item dx-summary__item--wide">
            <span className="dx-summary__label">结束原因</span>
            <span>{stopReason ? stopReasonLabel(stopReason) : '未结束'}</span>
          </div>
        </div>

        <div className="row dx-actions">
          <button
            type="button"
            className="btn btn--primary"
            onClick={onRestart}
            disabled={restarting}
          >
            {restarting ? '创建中…' : '再诊断一次'}
          </button>
          <Link to="/diagnosis" className="btn btn--ghost">
            返回诊断首页
          </Link>
        </div>
      </section>

      {provisional ? (
        <div className="notice notice--warn" role="note">
          <strong>
            结论为暂定（<code>provisional=true</code>）
          </strong>
          <span>
            这次诊断的证据还不够充分：档位可能随之后几次作答变化。多答几题、或隔几天再做一次诊断，
            结论会更稳。
          </span>
        </div>
      ) : null}

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">知识点结论（三档）</h2>
          <span className="muted">
            {entries.length > 0 ? `共 ${entries.length} 个知识点` : '等待结论'}
          </span>
        </div>

        {verdict.loading && data === null ? <LoadingBlock label="正在计算结论…" /> : null}

        {!verdict.loading && verdict.error !== null ? (
          <ErrorState
            error={verdict.error}
            title="结论加载失败"
            onRetry={verdict.reload}
            hint="GET .../verdict 需要登录且会话属于当前空间；404 多为会话不存在。"
          />
        ) : null}

        {!verdict.loading && verdict.error === null && entries.length === 0 ? (
          <EmptyState
            glyph="📭"
            title="还没有可判定的结论"
            description="本次会话没有产生可用的知识点证据（例如一题未答就停止）。再答几题，或重新开始一次诊断。"
            action={
              <button type="button" className="btn btn--primary btn--sm" onClick={onRestart} disabled={restarting}>
                {restarting ? '创建中…' : '再诊断一次'}
              </button>
            }
          />
        ) : null}

        {entries.length > 0 ? <VerdictList entries={entries} names={names} /> : null}
      </section>
    </>
  );
}

// -------------------------------------------------------------------- 页面

/**
 * ``/diagnosis/:sessionId``：逐题诊断 +
 * 进度 n/20 +
 * 停止 +
 * 结论（三档 / 知识点 / provisional）。
 *
 * 数据流：
 * 1. ``GET /diagnosis/sessions/{id}`` 打开会话（loading / error / 内容三态）；
 * 2. ``status === 'active'`` 时反复 ``GET .../next-question`` 出题、
 *    ``POST .../answer`` 自评作答（每次作答拿到最新会话投影，进度立即更新）；
 * 3. 会话结束（手动 / 规则触发）后切到 ``GET .../verdict`` 的三档结论。
 */
export default function DiagnosisSessionPage(): ReactElement {
  const { sessionId: rawSessionId } = useParams<{ sessionId: string }>();
  const sessionId = rawSessionId ?? '';
  const sessionIdValid = isUuid(sessionId);
  const navigate = useNavigate();
  const toast = useToast();
  const { names } = useKnowledgeNames(true);

  const session = useAsyncData(() => getDiagnosisSession(sessionId), [sessionId], {
    enabled: sessionIdValid,
  });
  const reloadSession = session.reload;

  // 本地「作答后拿到的会话投影」优先于首次 GET 的结果；按 session_id 归属，
  // 换会话时旧状态自动失效，不会串页。
  const [live, setLive] = useState<LiveSession | null>(null);
  const current = live !== null && live.sessionId === sessionId ? live.session : session.data;

  const [loaded, setLoaded] = useState<LoadedQuestion | null>(null);
  const question = loaded !== null && loaded.sessionId === sessionId ? loaded.question : null;
  const shownAt = loaded !== null && loaded.sessionId === sessionId ? loaded.shownAt : null;

  const [questionLoading, setQuestionLoading] = useState(false);
  const [questionFailure, setQuestionFailure] = useState<QuestionFailure | null>(null);
  const questionError =
    questionFailure !== null && questionFailure.sessionId === sessionId
      ? questionFailure.error
      : null;
  const [exhaustedFor, setExhaustedFor] = useState<string | null>(null);
  const exhausted = exhaustedFor === sessionId;
  const [nonce, setNonce] = useState(0);

  const [submitting, setSubmitting] = useState(false);
  const [answerError, setAnswerError] = useState<ApiError | null>(null);
  const [stopping, setStopping] = useState(false);
  const [restarting, setRestarting] = useState(false);

  const active = current?.status === 'active';
  const asked = current?.asked_count ?? 0;
  const budget = budgetOf(current?.question_budget);
  // 预算用尽 / 后端明确没有下一题：都属于「没有可出的题」，给结束入口而不是空转。
  const budgetReached = asked >= budget;
  const outOfQuestions = exhausted || budgetReached;
  // 出题请求还没落地（effect 尚未跑）的「空档帧」也按加载态渲染，避免卡片一闪空白。
  const waitingForQuestion =
    questionLoading || (question === null && questionError === null && !outOfQuestions);

  useEffect(() => {
    if (current !== null) rememberLastSessionId(current.session_id);
  }, [current]);

  // 出题：active 且未到预算、未确认「无题可出」时拉下一题。
  // 作答成功会让 asked_count 增长，从而自然触发下一题，无需命令式串行。
  useEffect(() => {
    if (!sessionIdValid || !active) return;
    if (asked >= budget) return;
    if (exhaustedFor === sessionId) return;

    let cancelled = false;
    setQuestionLoading(true);
    setQuestionFailure(null);
    getNextQuestion(sessionId)
      .then((next) => {
        if (cancelled) return;
        if (next === null) {
          setExhaustedFor(sessionId);
          setLoaded(null);
          return;
        }
        setLoaded({ sessionId, question: next, shownAt: Date.now() });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const apiError = asApiError(error);
        setQuestionFailure({ sessionId, error: apiError });
        setLoaded(null);
        toast.error(errorMessage(apiError));
        if (apiError.status === 409) {
          // 会话可能已在别处结束：回读会话，让页面切到结论视图。
          setLive(null);
          reloadSession();
        }
      })
      .finally(() => {
        if (!cancelled) setQuestionLoading(false);
      });

    return () => {
      cancelled = true;
    };
    // deps 只用原始值 + 稳定引用：asked 变化即代表「答完一题，该出下一题」。
  }, [sessionId, sessionIdValid, active, asked, budget, exhaustedFor, nonce, reloadSession, toast]);

  async function handleAnswer(isCorrect: boolean): Promise<void> {
    if (question === null || submitting) return;
    const target = question;
    const durationMs =
      shownAt === null
        ? null
        : Math.round(Math.min(MAX_DURATION_MS, Math.max(0, Date.now() - shownAt)));

    setSubmitting(true);
    setAnswerError(null);
    try {
      const result = await answerQuestion(sessionId, {
        question_id: target.question_id,
        is_correct: isCorrect,
        duration_ms: durationMs,
      });
      setLoaded(null);
      setLive({ sessionId, session: result.session });
      if (result.stopped) {
        toast.info(`诊断已结束：${stopReasonLabel(result.stop_reason)}`);
      }
    } catch (error) {
      const apiError = asApiError(error);
      setAnswerError(apiError);
      toast.error(errorMessage(apiError));
      if (apiError.status === 409) {
        setLive(null);
        reloadSession();
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleStop(): Promise<void> {
    if (stopping) return;
    setStopping(true);
    try {
      const stopped = await stopDiagnosisSession(sessionId);
      setLoaded(null);
      setLive({ sessionId, session: stopped });
      toast.success('已停止诊断，下面是本次结论。');
    } catch (error) {
      const apiError = asApiError(error);
      toast.error(errorMessage(apiError));
      if (apiError.status === 409) reloadSession();
    } finally {
      setStopping(false);
    }
  }

  async function handleRestart(): Promise<void> {
    if (restarting) return;
    setRestarting(true);
    try {
      const created = await createDiagnosisSession(null);
      rememberLastSessionId(created.session_id);
      setLive(null);
      setLoaded(null);
      setExhaustedFor(null);
      setQuestionFailure(null);
      setAnswerError(null);
      navigate(`/diagnosis/${created.session_id}`);
    } catch (error) {
      toast.error(errorMessage(asApiError(error)));
    } finally {
      setRestarting(false);
    }
  }

  if (!sessionIdValid) {
    return (
      <PageFrame>
        <section className="card">
          <EmptyState
            glyph="🔗"
            title="会话 ID 不合法"
            description="路由里的 session_id 必须是 UUID（8-4-4-4-12），请从诊断首页重新开始。"
            action={
              <Link to="/diagnosis" className="btn btn--primary btn--sm">
                返回诊断首页
              </Link>
            }
          />
        </section>
      </PageFrame>
    );
  }

  if (session.loading && current === null) {
    return (
      <PageFrame>
        <section className="card">
          <LoadingBlock label="正在打开诊断会话…" />
        </section>
      </PageFrame>
    );
  }

  if (session.error !== null && current === null) {
    return (
      <PageFrame>
        <section className="card">
          <ErrorState
            error={session.error}
            title="诊断会话打开失败"
            onRetry={reloadSession}
            hint="GET /diagnosis/sessions/{id} 需要登录且会话属于当前空间：404 多为会话不存在，403 多为空间/权限不一致。"
            />
        </section>
      </PageFrame>
    );
  }

  if (current === null) {
    return (
      <PageFrame>
        <section className="card">
          <EmptyState
            glyph="🧭"
            title="没有可以显示的会话"
            description="后端没有返回会话内容，请回到诊断首页重新开始。"
            action={
              <Link to="/diagnosis" className="btn btn--ghost btn--sm">
                返回诊断首页
              </Link>
            }
          />
        </section>
      </PageFrame>
    );
  }

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">诊断会话</h1>
          <p className="page__subtitle">
            {sessionStatusLabel(current.status)} · 进度 {asked}/{budget} 题 · 开始于{' '}
            {formatDateTime(current.started_at)}
            {current.ended_at ? ` · 结束于 ${formatDateTime(current.ended_at)}` : ''}
          </p>
        </div>
        <div className="row">
          {active ? (
            <button
              type="button"
              className="btn btn--danger"
              onClick={() => {
                void handleStop();
              }}
              disabled={stopping}
            >
              {stopping ? '停止中…' : '停止诊断'}
            </button>
          ) : null}
          <Link to="/diagnosis" className="btn btn--ghost">
            ← 诊断首页
          </Link>
        </div>
      </header>

      <section className="dx-progress" aria-label="诊断进度">
        <div className="dx-progress__head">
          <span>
            进度 <strong>{asked}</strong> / {budget} 题
          </span>
          <span className="muted">{Math.round(progressOf(asked, budget))}%</span>
        </div>
        <div
          className="mastery-bar"
          role="img"
          aria-label={`已完成 ${asked} / ${budget} 题`}
        >
          <span
            className="mastery-bar__fill"
            style={{ width: `${progressOf(asked, budget)}%` }}
          />
        </div>
      </section>

      {active ? (
        <section className="card">
          <div className="card__header">
            <h2 className="card__title">
              第 {Math.min(asked + 1, budget)} 题
            </h2>
            <span className="muted mono">GET .../next-question · POST .../answer</span>
          </div>

          {waitingForQuestion ? <LoadingBlock label="正在出题…" /> : null}

          {!questionLoading && questionError !== null ? (
            <ErrorState
              error={questionError}
              title="下一题加载失败"
              onRetry={() => {
                setQuestionFailure(null);
                setNonce((value) => value + 1);
              }}
              hint="409 = 会话已结束或预算已用尽，可先停止（或刷新）再看结论；网络错误直接重试。"
            />
          ) : null}

          {!questionLoading && questionError === null && outOfQuestions ? (
            <EmptyState
              glyph="🧾"
              title={budgetReached ? `已经答满 ${budget} 题` : '没有更多可出的题了'}
              description={
                budgetReached
                  ? '题量预算已用尽（后端会按停诊规则收束会话）。结束本次诊断即可查看已有结论。'
                  : '本空间里暂时没有满足条件的题，或本会话已经覆盖完可用题目。可以结束本次诊断看已有结论，也可以重试。'
              }
              action={
                <div className="row">
                  <button
                    type="button"
                    className="btn btn--primary btn--sm"
                    onClick={() => {
                      void handleStop();
                    }}
                    disabled={stopping}
                  >
                    {stopping ? '停止中…' : '结束并查看结论'}
                  </button>
                  {budgetReached ? null : (
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      onClick={() => {
                        setExhaustedFor(null);
                        setNonce((value) => value + 1);
                      }}
                    >
                      再试一次
                    </button>
                  )}
                </div>
              }
            />
          ) : null}

          {question !== null ? (
            <QuestionPanel
              question={question}
              names={names}
              submitting={submitting}
              answerError={answerError}
              onAnswer={(isCorrect) => {
                void handleAnswer(isCorrect);
              }}
            />
          ) : null}
        </section>
      ) : (
        <VerdictPanel
          session={current}
          names={names}
          restarting={restarting}
          onRestart={() => {
            void handleRestart();
          }}
        />
      )}
    </div>
  );
}