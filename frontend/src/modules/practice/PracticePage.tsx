import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { ApiError } from '../../kernel/api/client';
import type { AttemptCreatePayload, AttemptEvent, KnowledgeState } from '../../kernel/api/types';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { knowledgeLabel, useKnowledgeNames } from '../../kernel/hooks/useKnowledgeNames';
import { enqueueAttempt, listPending, removePending } from '../../kernel/offline/queue';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { MasteryBadge, masteryDelta, MasteryBar } from '../../kernel/ui/MasteryBadge';
import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import {
  getDueReviews,
  getNextSelection,
  getPracticeQuestion,
  listPracticeQuestions,
  listQuestionsForKnowledgePoint,
  listStatesFor,
  newClientAttemptId,
  readDueReview,
  readSelectedQuestions,
} from './api';
import {
  autoEvidenceType,
  evidenceLabel,
  EXPECTED_DURATION_MS,
  FIXED_HINT_LEVEL,
  hintLabel,
  isIndependent,
  parsePracticeSource,
  practiceSourceLabel,
  weightSourceLabel,
} from './evidence';
import type { PracticeSource } from './evidence';
import { judgeAnswer } from './judge';
import { describeQueueError, shouldQueueOffline, submitAttemptCompat, useOfflineSync } from './offline';
import { OfflineStatusBar } from './OfflineStatusBar';
import { normalizePracticeOptions } from './options';
import type { PracticeOption } from './options';
import { PhotoCapture } from './PhotoCapture';
import './practice.css';

const PICKER_LIMIT = 10;

/** 选题得到的一道题，``source`` 决定证据类型（见 ``evidence.autoEvidenceType``）。 */
interface PickedQuestion {
  questionId: string;
  source: PracticeSource;
}

/**
 * 选题链路（每次失败都不阻断下一步，三步全空时抛出最后一个错误）：
 *
 * 1. **到期复习**：``GET /planning/due`` → 取到期任务。后端 ``DueTaskOut`` 只给
 *    ``knowledge_point_id``（没有 ``question_id``），所以用
 *    ``GET /questions/?knowledge_point_id=...`` 换一道该知识点的题复测；
 * 2. **新题**：``POST /planning/selection/next``（AQSE 选题）；
 * 3. **回退**：``GET /questions/?limit=10`` 取题库前几道（随机/最近）。
 */
async function pickPracticeQuestion(): Promise<PickedQuestion | null> {
  let lastError: unknown = null;

  try {
    const due = await getDueReviews();
    for (const raw of due) {
      const review = readDueReview(raw);
      if (!review) continue;
      if (review.question_id && isUuid(review.question_id)) {
        return { questionId: review.question_id, source: 'review' };
      }
      if (review.knowledge_point_id && isUuid(review.knowledge_point_id)) {
        const questions = await listQuestionsForKnowledgePoint(review.knowledge_point_id, 1);
        const first = questions.items[0];
        if (first) return { questionId: first.question_id, source: 'review' };
      }
    }
  } catch (error) {
    lastError = error;
  }

  try {
    const selected = readSelectedQuestions(await getNextSelection(PICKER_LIMIT)).find((item) =>
      isUuid(item.question_id),
    );
    if (selected) return { questionId: selected.question_id, source: 'new' };
  } catch (error) {
    lastError = error;
  }

  try {
    const fallback = await listPracticeQuestions(PICKER_LIMIT);
    const first = fallback.items[0];
    if (first) return { questionId: first.question_id, source: 'fallback' };
  } catch (error) {
    lastError = error;
  }

  if (lastError) throw lastError;
  return null;
}

/**
 * 练习页：选题 / 作答 / 离线队列状态条 / 拍题入口。
 *
 * 提交作答走 :func:`./offline.submitAttemptCompat`（线上与离线重放共用），
 * 断网时转存 :mod:`../../kernel/offline/queue`，由 :func:`./offline.useOfflineSync`
 * 在页面加载、网络恢复时自动重放。
 */
export default function PracticePage(): ReactElement {
  const [searchParams, setSearchParams] = useSearchParams();
  const { currentSpaceId, user } = useAuth();
  // 离线队列的同步编排挂在这里（练习页常驻组件）：进入页面、网络恢复、切 space 时自动重放。
  const offline = useOfflineSync(currentSpaceId, user?.user_id ?? null);
  const questionId = searchParams.get('questionId');
  const source = parsePracticeSource(searchParams.get('source'));

  const pick = (id: string, nextSource: PracticeSource | null): void =>
    setSearchParams(nextSource ? { questionId: id, source: nextSource } : { questionId: id });
  const clear = (): void => setSearchParams({});

  return (
    <div className="page">
      <OfflineStatusBar
        online={offline.online}
        pending={offline.pending}
        blocked={offline.blocked}
        supported={offline.supported}
        syncing={offline.syncing}
        lastSyncedAt={offline.lastSyncedAt}
        lastError={offline.lastError}
        onSync={offline.syncNow}
      />
      {questionId ? (
        <PracticeRunner
          key={questionId}
          questionId={questionId}
          source={source}
          onExit={clear}
          pendingCount={offline.pending}
        />
      ) : (
        <PracticePicker onPick={pick} />
      )}
    </div>
  );
}

// --------------------------------------------------------------------- 选题

function PracticePicker({
  onPick,
}: {
  onPick: (questionId: string, source: PracticeSource | null) => void;
}): ReactElement {
  const { currentSpaceId } = useAuth();
  const list = useAsyncData(() => listPracticeQuestions(PICKER_LIMIT), [currentSpaceId]);
  const [manualId, setManualId] = useState('');
  const [manualError, setManualError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [pickError, setPickError] = useState<string | null>(null);

  const questions = list.data?.items ?? [];

  const handleAutoPick = async (): Promise<void> => {
    setPicking(true);
    setPickError(null);
    try {
      const picked = await pickPracticeQuestion();
      if (!picked) {
        setPickError('没有可用的题目：到期复习、AQSE 选题、题库回退都没取到题。');
        return;
      }
      onPick(picked.questionId, picked.source);
    } catch (error) {
      setPickError(
        error instanceof ApiError
          ? error.displayMessage
          : '智能选题失败，请稍后重试，或在下方手动输入 question_id。',
      );
    } finally {
      setPicking(false);
    }
  };

  return (
    <>
      <header className="page__header">
        <div>
          <h1 className="page__title">练习</h1>
          <p className="page__subtitle">
            选一道题作答。提交后由后端记一条作答证据，并返回该次作答的证据权重与五级状态。
            「智能选题」优先到期复习，其次 AQSE 新题，最后回退题库随机。
            弱网 / 断网时作答会先存本机，联网后自动重放；纸质题可「拍照 / 选图」上传成图文材料。
          </p>
        </div>
        <div className="practice-manual-wrap">
          <div className="row">
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => void handleAutoPick()}
              disabled={picking}
            >
              {picking ? '选题中…' : '智能选题'}
            </button>
            <PhotoCapture />
          </div>
          {pickError ? (
            <p className="field__error" role="alert">
              {pickError}
            </p>
          ) : null}
          <form
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              const trimmed = manualId.trim();
              if (!trimmed) return;
              // 后端路径参数是 UUID：非 UUID 会得到 422（validation_failed），
              // 与「题目不存在」的 404 是两种错误，这里先拦掉格式问题。
              if (!isUuid(trimmed)) {
                setManualError(
                  'question_id 必须是 UUID（8-4-4-4-12，例如 3f1c2a9e-1b7d-4c3e-9a55-0d6f8b2c7e41）。格式不对会被后端判为 422。',
                );
                return;
              }
              setManualError(null);
              onPick(trimmed, null);
            }}
          >
            <input
              className="input practice-manual"
              placeholder="直接输入 question_id（UUID）"
              value={manualId}
              onChange={(event) => {
                setManualId(event.target.value);
                if (manualError) setManualError(null);
              }}
              aria-label="question id"
              aria-invalid={manualError !== null}
            />
            <button type="submit" className="btn btn--ghost" disabled={!manualId.trim()}>
              打开
            </button>
          </form>
          {manualError ? (
            <p className="field__error" role="alert">
              {manualError}
            </p>
          ) : null}
        </div>
      </header>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">最近可练题目</h2>
          <span className="muted">最多 {PICKER_LIMIT} 道</span>
        </div>

        {list.loading ? <LoadingBlock label="加载题目…" /> : null}
        {!list.loading && list.error ? (
          <ErrorState error={list.error} title="题目加载失败" onRetry={list.reload} />
        ) : null}
        {!list.loading && !list.error && questions.length === 0 ? (
            <EmptyState
              glyph="✏️"
              title="题库里还没有可练的题"
              description="先去题库导入题目，或在上面直接输入一个 question_id。"
              action={
                <Link to="/questions/import" className="btn btn--primary btn--sm">
                  去导入题目
                </Link>
              }
            />
        ) : null}

        {questions.length > 0 ? (
          <ul className="practice-picker">
            {questions.map((question) => (
              <li key={question.question_id} className="practice-picker__item">
                <div className="practice-picker__main">
                  <span className="badge badge--outline">{question.question_type}</span>
                  <span className="practice-picker__stem">{question.stem}</span>
                  <span className="muted">
                    v{question.version} · 知识点 {question.knowledge_point_ids.length} 个
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={() => onPick(question.question_id, null)}
                >
                  练这道
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    </>
  );
}

// --------------------------------------------------------------------- 作答

/**
 * 题目详情加载失败的文案：按后端 code 分成「ID 格式不对（422 validation_failed）」
 * 与「题目不存在（404 question_not_found）」两套，不再一律说「后端返回 404」。
 */
function describeQuestionLoadError(error: ApiError | null): {
  title: string;
  hint: string;
  retryable: boolean;
} {
  if (error && (error.code === 'validation_failed' || error.status === 422)) {
    return {
      title: '题目 ID 格式不对',
      hint: 'question_id 必须是 UUID（8-4-4-4-12）。请回到列表点「练这道」，或粘贴完整 UUID 后再打开。',
      retryable: false,
    };
  }
  if (error && (error.code === 'question_not_found' || error.status === 404)) {
    return {
      title: '题目不存在',
      hint: '该题不在当前 space / 学段可见范围内，或已被归档；换一道题再试。',
      retryable: false,
    };
  }
  return {
    title: '题目加载失败',
    hint: '若刚切换 space，可重试一次；确认后端已启动且当前 space 上下文有效。',
    retryable: true,
  };
}

interface RunnerProps {
  questionId: string;
  source: PracticeSource | null;
  onExit: () => void;
  /** 当前全局待同步条数（离线保存后展示在卡片里）。 */
  pendingCount: number;
}

function PracticeRunner({
  questionId,
  source,
  onExit,
  pendingCount,
}: RunnerProps): ReactElement {
  const toast = useToast();
  const { currentSpaceId, user } = useAuth();
  const { names } = useKnowledgeNames(true);

  const questionState = useAsyncData(() => getPracticeQuestion(questionId), [questionId]);
  const question = questionState.data;

  const [statesVersion, setStatesVersion] = useState(0);
  const statesState = useAsyncData(
    () =>
      question
        ? listStatesFor(question.knowledge_point_ids)
        : Promise.resolve({ items: [], empty: [] }),
    [questionId, statesVersion],
    { enabled: Boolean(question) },
  );

  const [responseText, setResponseText] = useState('');
  const [selfCorrect, setSelfCorrect] = useState<'yes' | 'no' | null>(null);
  const [viewedSolution, setViewedSolution] = useState(false);
  const [errorType, setErrorType] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<AttemptEvent | null>(null);
  /**
   * 断网时已成功入队的那条作答。不伪造 ``AttemptEvent``（没有服务端返回的权重），
   * 只用于：① 锁住表单防止重复提交；② 侧栏展示「已离线保存 / 待同步」状态。
   */
  const [offlineSaved, setOfflineSaved] = useState<{
    clientAttemptId: string;
    savedAt: number;
  } | null>(null);
  /** 离线记录已被自动重放成功（此时仍锁表单，但卡片改显示「已同步」）。 */
  const [offlineSynced, setOfflineSynced] = useState(false);
  const [beforeStates, setBeforeStates] = useState<KnowledgeState[] | null>(null);
  const startedAt = useRef<number>(Date.now());

  useEffect(() => {
    if (question) startedAt.current = Date.now();
  }, [question]);

  // 离线记录是否已被自动重放成功：pendingCount 变化时回查一次队列。
  // 找到 → 仍在队列；找不到 → 已被 flush 删除（或用户撤销），卡片改显示「已同步」。
  useEffect(() => {
    if (!offlineSaved) return undefined;
    let cancelled = false;
    void listPending()
      .then((records) => {
        if (cancelled) return;
        const stillQueued = records.some(
          (record) => record.client_attempt_id === offlineSaved.clientAttemptId,
        );
        if (!stillQueued) setOfflineSynced(true);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [offlineSaved, pendingCount]);

  // 证据类型不再手选：到期复习 → E4，其余 → E1；「看过解析」仍强制 E3（后端硬规则）。
  // 提示等级固定 L0，所以不会触发「L2+ ⇒ E3」的约束。
  const evidenceType = autoEvidenceType(source, viewedSolution);

  const judged = useMemo(
    () => (question ? judgeAnswer(question.answer, responseText) : { gradable: false, correct: false, expected: null }),
    [question, responseText],
  );

  const effectiveCorrect = judged.gradable ? judged.correct : selfCorrect === 'yes';
  // 已入账（result）或已离线保存（offlineSaved）都锁表单：答案是同一份证据，不能重复提交。
  const locked = result !== null || offlineSaved !== null;
  const canSubmit =
    question !== null &&
    responseText.trim() !== '' &&
    (judged.gradable || selfCorrect !== null) &&
    !submitting &&
    !locked;

  /**
   * 选项归一化：``options`` 是后端声明为 ``Any`` 的字段。
   * 之前这里只取 ``key`` 就渲染成按钮，选项文本整段丢失（选择题没法作答）；
   * 现在拿到 ``{key,label}``，按钮同时显示字母与文本，点击仍只提交 ``key``。
   */
  const options = useMemo<PracticeOption[]>(
    () => (question ? normalizePracticeOptions(question.options) : []),
    [question],
  );

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!question || !canSubmit) return;

    const snapshot = statesState.data?.items ?? null;
    const durationMs = Math.max(0, Date.now() - startedAt.current);
    const trimmedErrorType = errorType.trim();

    // 先在 try 外构造：断网时要用同一个 payload（含 client_attempt_id）入离线队列。
    const payload: AttemptCreatePayload = {
      question_id: question.question_id,
      question_version: question.version,
      evidence_type: evidenceType,
      hint_level_used: FIXED_HINT_LEVEL,
      client_attempt_id: newClientAttemptId(),
      is_correct: effectiveCorrect,
      viewed_solution_before_answer: viewedSolution,
      duration_ms: durationMs,
      expected_duration_ms: EXPECTED_DURATION_MS,
      ...(trimmedErrorType && !effectiveCorrect ? { error_type: trimmedErrorType } : {}),
    };

    setSubmitting(true);
    try {
      const attempt = await submitAttemptCompat(payload);

      setBeforeStates(snapshot);
      setResult(attempt);
      setStatesVersion((current) => current + 1);
      toast.success(
        attempt.metadata.from_cache === true
          ? '这次作答此前已入账（幂等命中，未重复计分）'
          : '作答已记录',
      );
    } catch (error) {
      // 网络错误 / 超时：入本地队列，绝不丢作答（答案保留在输入框，幂等键已生成）。
      if (shouldQueueOffline(error)) {
        try {
          await enqueueAttempt(payload, {
            spaceId: currentSpaceId,
            userId: user?.user_id ?? null,
          });
          setOfflineSynced(false);
          setOfflineSaved({ clientAttemptId: payload.client_attempt_id, savedAt: Date.now() });
          toast.info('已离线保存，联网后自动提交');
        } catch (queueError) {
          toast.error(
            `网络不可用，且离线保存失败：${describeQueueError(queueError)}。答案仍保留在输入框，请勿关闭页面。`,
          );
        }
        return;
      }
      // 429 限流不是「断网」：不进离线队列（队列会把 429 当可重试并反复重放），
      // 直接把后端 Retry-After 说清楚，让用户等 N 秒再手动提交。
      if (error instanceof ApiError && error.status === 429) {
        toast.error(error.rateLimitMessage ?? '请求过于频繁，请稍后再试。');
        return;
      }
      toast.error(error instanceof ApiError ? error.displayMessage : '提交作答失败');
    } finally {
      setSubmitting(false);
    }
  };

  /** 撤销本地离线记录（例如这条作答本来就想作废）。 */
  const handleDiscardOffline = async (): Promise<void> => {
    if (!offlineSaved) return;
    try {
      await removePending(offlineSaved.clientAttemptId);
      setOfflineSynced(false);
      setOfflineSaved(null);
      toast.info('已撤销本地离线记录，可以重新作答');
    } catch (error) {
      toast.error(`撤销失败：${describeQueueError(error)}`);
    }
  };

  const handleRetry = (): void => {
    setResult(null);
    setResponseText('');
    setSelfCorrect(null);
    setErrorType('');
    startedAt.current = Date.now();
  };

  if (questionState.loading) {
    return <LoadingBlock label="加载题目…" />;
  }

  if (questionState.error || question === null) {
    const failure = describeQuestionLoadError(questionState.error);
    return (
      <>
        <header className="page__header">
          <button type="button" className="btn btn--ghost btn--sm" onClick={onExit}>
            ← 换一道题
          </button>
        </header>
        <ErrorState
          error={questionState.error}
          title={failure.title}
          onRetry={failure.retryable ? questionState.reload : undefined}
          hint={failure.hint}
        />
      </>
    );
  }

  const kpIds = result?.metadata.knowledge_point_ids ?? question.knowledge_point_ids;
  const beforeMap = new Map((beforeStates ?? []).map((state) => [state.knowledge_point_id, state]));
  // ``items`` 是有证据的状态；``empty`` 是显式查询但尚无证据的知识点（provisional 空状态）。
  const afterMap = new Map(
    [...(statesState.data?.items ?? []), ...(statesState.data?.empty ?? [])].map((state) => [
      state.knowledge_point_id,
      state,
    ]),
  );

  return (
    <>
      <header className="page__header">
        <div>
          <h1 className="page__title">作答</h1>
          <p className="page__subtitle">
            本次作答会写成一条 <code>attempt_events</code> 证据；权重由后端按六档表填充。
          </p>
        </div>
        <div className="row">
          {source ? (
            <span className="badge badge--outline">{practiceSourceLabel(source)}</span>
          ) : null}
          <button type="button" className="btn btn--ghost btn--sm" onClick={onExit}>
            换一道题
          </button>
          {result ? (
            <button type="button" className="btn btn--primary btn--sm" onClick={handleRetry}>
              再试一次
            </button>
          ) : null}
        </div>
      </header>

      <div className="practice-layout">
        <form className="practice-form" onSubmit={(event) => void handleSubmit(event)}>
          <section className="card">
            <div className="row">
              <span className="badge badge--violet">{question.question_type}</span>
              <span className="badge badge--outline">v{question.version}</span>
              {question.knowledge_point_ids.map((id) => (
                <span key={id} className="badge badge--sky">
                  {knowledgeLabel(names, id)}
                </span>
              ))}
            </div>
            <h2 className="practice-stem">{question.stem}</h2>

            {options.length > 0 ? (
              <div className="practice-options">
                <span className="muted">可选答案（点击选项填入对应字母）</span>
                <div className="practice-options__list">
                  {options.map((option) => {
                    const active = responseText.trim() === option.key;
                    return (
                      <button
                        key={option.key}
                        type="button"
                        className={`chip practice-option${active ? ' chip--active' : ''}`}
                        aria-pressed={active}
                        disabled={locked}
                        title={`选择 ${option.key}`}
                        onClick={() => setResponseText(option.key)}
                      >
                        <span className="practice-option__key">{option.key}</span>
                        {option.label && option.label !== option.key ? (
                          <span className="practice-option__label">{option.label}</span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : null}

            <div className="field">
              <label htmlFor="practice-answer">你的答案</label>
              <textarea
                id="practice-answer"
                className="textarea"
                placeholder="写下答案（选择题可填选项字母；计算题填结果）"
                value={responseText}
                disabled={submitting || locked}
                onChange={(event) => setResponseText(event.target.value)}
              />
              {responseText.trim() === '' ? (
                <span className="field__hint">需要先作答才能提交。</span>
              ) : judged.gradable ? (
                <span className="field__hint">
                  自动判分：{judged.correct ? '✅ 与标准答案一致' : `❌ 与标准答案不一致（期望 ${judged.expected ?? '—'}）`}
                </span>
              ) : (
                <span className="field__hint">
                  该题没有可自动比对的标准答案，请在右侧「自评」里选择本次是否答对。
                </span>
              )}
            </div>

            {!judged.gradable ? (
              <fieldset className="practice-fieldset">
                <legend>自评（无标准答案的题）</legend>
                <label className="checkbox">
                  <input
                    type="radio"
                    name="self-correct"
                    checked={selfCorrect === 'yes'}
                    disabled={locked}
                    onChange={() => setSelfCorrect('yes')}
                  />
                  我答对了
                </label>
                <label className="checkbox">
                  <input
                    type="radio"
                    name="self-correct"
                    checked={selfCorrect === 'no'}
                    disabled={locked}
                    onChange={() => setSelfCorrect('no')}
                  />
                  我答错了
                </label>
              </fieldset>
            ) : null}
          </section>

          <section className="card">
            <h2 className="card__title">证据与提示</h2>
            <p className="card__subtitle">
              证据类型不再手选：到期复习记 E4（延迟复测），新题 / 随机记 E1（独立作答），
              提示等级固定 L0；勾选「看过解析」仍按后端硬规则改记 E3。
            </p>

            <div className="grid-2">
              <div className="field">
                <span className="stat__label">提示等级（固定）</span>
                <span className="badge badge--outline">{hintLabel(FIXED_HINT_LEVEL)}</span>
              </div>

              <div className="field">
                <span className="stat__label">证据类型（自动判定）</span>
                <span className="badge badge--violet">
                  {evidenceType} · {evidenceLabel(evidenceType)}
                </span>
                <span className="field__hint">
                  {viewedSolution
                    ? '已勾选「看过解析」：按硬规则记为 E3，不算独立掌握。'
                    : source === 'review'
                      ? '来自到期复习：记为 E4（延迟复测）。'
                      : '新题 / 随机：记为 E1（独立作答）。'}
                </span>
              </div>
            </div>

            <label className="checkbox practice-solution-check">
              <input
                type="checkbox"
                checked={viewedSolution}
                disabled={locked}
                onChange={(event) => setViewedSolution(event.target.checked)}
              />
              作答前看过解析 / 完整解答
            </label>

            {!effectiveCorrect ? (
              <div className="field">
                <label htmlFor="practice-error">错误类型（可选）</label>
                <input
                  id="practice-error"
                  className="input"
                  placeholder="例如：符号错误 / 概念混淆 / 计算失误"
                  value={errorType}
                  maxLength={64}
                  disabled={submitting || locked}
                  onChange={(event) => setErrorType(event.target.value)}
                />
              </div>
            ) : null}

            <button
              type="submit"
              className="btn btn--primary btn--block"
              disabled={!canSubmit || locked}
            >
              {submitting
                ? '提交中…'
                : offlineSynced
                  ? '已同步到服务端'
                  : offlineSaved
                    ? '已离线保存'
                    : result !== null
                      ? '已提交'
                      : '提交作答'}
            </button>
          </section>
        </form>

        <aside className="practice-aside">
          {offlineSaved !== null ? (
            <section className="card practice-result practice-result--offline">
              <div className="row row--between">
                <h2 className="card__title">
                  {offlineSynced ? '已同步到服务端' : '已离线保存'}
                </h2>
                <span className={`badge ${offlineSynced ? 'badge--emerald' : 'badge--amber'}`}>
                  {offlineSynced ? '已同步' : '待同步'}
                </span>
              </div>
              <p className="practice-offline-note">
                {offlineSynced ? (
                  <>
                    这条作答已由离线队列重放成功（<code>POST /attempts</code>）。幂等键
                    <code> client_attempt_id</code> 未变，因此只入账一次，权重与五级状态可在题库 / 报告中查看。
                  </>
                ) : (
                  <>
                    这条作答已存入本机 IndexedDB 队列，联网后会自动重放 <code>POST /attempts</code>；
                    幂等键 <code>client_attempt_id</code> 已固定，重放只会入账一次。
                  </>
                )}
              </p>
              <p className="practice-attempt-id mono">
                client_attempt_id: {offlineSaved.clientAttemptId}
              </p>
              <p className="muted practice-offline-card__meta">
                当前待同步 {pendingCount} 条 · 保存于{' '}
                {new Date(offlineSaved.savedAt).toLocaleTimeString('zh-CN', {
                  hour12: false,
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </p>
              {offlineSynced ? null : (
                <div className="row practice-offline-card__actions">
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    onClick={() => void handleDiscardOffline()}
                  >
                    撤销这条离线记录
                  </button>
                  <span className="muted">
                    若原请求其实已到达后端，撤销后重新提交会产生重复证据。
                  </span>
                </div>
              )}
            </section>
          ) : result === null ? (
            <section className="card">
              <h2 className="card__title">提交后会发生什么</h2>
              <ul className="practice-tips">
                <li>
                  <code>POST /attempts</code> 写入一条证据，返回 <code>evidence_weight</code> 与
                  <code> weight_source</code>。
                </li>
                <li>随后刷新该知识点的五级状态（Beta 后验的读时派升值）。</li>
                <li>
                  <code>client_attempt_id</code> 保证同一作答只入账一次；重复提交返回原事件。
                </li>
                <li>
                  断网 / 超时会把作答存进本机队列（IndexedDB），联网后自动重放，不丢作答。
                </li>
              </ul>
              <div className="practice-photo-footer">
                <PhotoCapture label="拍照上传纸质题" />
              </div>
            </section>
          ) : (
            <AttemptResult
              attempt={result}
              kpIds={kpIds}
              beforeMap={beforeMap}
              afterMap={afterMap}
              statesLoading={statesState.loading}
              statesError={statesState.error}
              onRetryStates={statesState.reload}
              names={names}
            />
          )}
        </aside>
      </div>
    </>
  );
}

// ----------------------------------------------------------------- 结果展示

interface AttemptResultProps {
  attempt: AttemptEvent;
  kpIds: readonly string[];
  beforeMap: ReadonlyMap<string, KnowledgeState>;
  afterMap: ReadonlyMap<string, KnowledgeState>;
  statesLoading: boolean;
  statesError: ApiError | null;
  onRetryStates: () => void;
  names: ReadonlyMap<string, string>;
}

function AttemptResult({
  attempt,
  kpIds,
  beforeMap,
  afterMap,
  statesLoading,
  statesError,
  onRetryStates,
  names,
}: AttemptResultProps): ReactElement {
  return (
    <>
      <section className={`card practice-result${attempt.is_correct ? ' practice-result--ok' : ' practice-result--bad'}`}>
        <div className="row row--between">
          <h2 className="card__title">本次作答已入账</h2>
          <span className={`badge ${attempt.is_correct ? 'badge--emerald' : 'badge--amber'}`}>
            {attempt.is_correct ? '判定：答对' : '判定：答错'}
          </span>
        </div>

        <div className="practice-weight">
          <span className="stat__label">evidence_weight</span>
          <span className="practice-weight__value">{attempt.evidence_weight.toFixed(3)}</span>
          <span className="muted">{weightSourceLabel(attempt.weight_source)}</span>
        </div>

        <dl className="practice-facts">
          <div>
            <dt>证据类型</dt>
            <dd>
              {attempt.evidence_type} · {evidenceLabel(attempt.evidence_type)}
            </dd>
          </div>
          <div>
            <dt>提示等级</dt>
            <dd>{hintLabel(attempt.hint_level_used)}</dd>
          </div>
          <div>
            <dt>看过解析</dt>
            <dd>{attempt.viewed_solution_before_answer ? '是' : '否'}</dd>
          </div>
          <div>
            <dt>计入独立掌握</dt>
            <dd>{isIndependent(attempt.evidence_type) ? '是' : '否'}</dd>
          </div>
          <div>
            <dt>幂等命中</dt>
            <dd>{attempt.metadata.from_cache === true ? '是（原事件）' : '否（新事件）'}</dd>
          </div>
          <div>
            <dt>耗时</dt>
            <dd>{attempt.duration_ms === null ? '—' : `${Math.round(attempt.duration_ms / 1000)} 秒`}</dd>
          </div>
        </dl>

        <p className="practice-attempt-id mono">attempt_id: {attempt.attempt_id}</p>
      </section>

      <section className="card">
        <h2 className="card__title">掌握状态变化</h2>
        {statesLoading ? <LoadingBlock label="正在刷新五级状态…" /> : null}
        {!statesLoading && statesError ? (
          <ErrorState
            error={statesError}
            title="状态刷新失败"
            onRetry={onRetryStates}
            hint="作答已经入账；状态接口失败不影响证据。"
          />
        ) : null}

        {!statesLoading && !statesError && kpIds.length === 0 ? (
          <p className="muted">该题没有关联知识点，因此没有状态变化。</p>
        ) : null}

        {!statesLoading && !statesError && kpIds.length > 0 ? (
          <ul className="practice-states">
            {kpIds.map((id) => {
              const before = beforeMap.get(id);
              const after = afterMap.get(id);
              const delta = masteryDelta(before?.mastery_level, after?.mastery_level);
              const probDelta =
                before && after ? after.mastery_prob - before.mastery_prob : null;
              return (
                <li key={id} className="practice-state">
                  <div className="spread">
                    <span className="practice-state__name">{knowledgeLabel(names, id)}</span>
                    <span className="practice-state__flow">
                      {before ? <MasteryBadge level={before.mastery_level} size="sm" /> : <span className="badge badge--outline badge--sm">首次</span>}
                      <span aria-hidden="true">→</span>
                      {after ? (
                        <MasteryBadge level={after.mastery_level} size="sm" />
                      ) : (
                        <span className="badge badge--outline badge--sm">无状态</span>
                      )}
                      {delta !== 0 && after ? (
                        <span className={`badge badge--sm ${delta > 0 ? 'badge--emerald' : 'badge--amber'}`}>
                          {delta > 0 ? '升级' : '降级'}
                        </span>
                      ) : null}
                    </span>
                  </div>
                  {after ? <MasteryBar probability={after.mastery_prob} /> : null}
                  <div className="spread practice-state__meta">
                    <span>
                      {after
                        ? `后验 ${(after.mastery_prob * 100).toFixed(1)}% · 独立证据 ${after.independent_sample_count} 条`
                        : '状态暂不可用'}
                      {after?.provisional ? ' · 待复测确认' : ''}
                    </span>
                    {probDelta !== null ? (
                      <span className={probDelta >= 0 ? 'delta-up' : 'delta-down'}>
                        {probDelta >= 0 ? '+' : ''}
                        {(probDelta * 100).toFixed(1)} 个百分点
                      </span>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}

        <p className="practice-note">
          五级状态由后端 <code>mastery_mapping</code> 按确定性阈值产出；前端只展示，不重算。
          若状态没有变化，说明本次证据还不足以跨过阈值（例如提示后作答只记 E3）。
        </p>
      </section>
    </>
  );
}