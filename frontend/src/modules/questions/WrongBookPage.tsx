import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { ApiError, api } from '../../kernel/api/client';
import type { Question } from '../../kernel/api/types';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import { addMySetItem, getQuestion, listMySet, removeMySetItem } from './api';
import type { SetItem } from './api';
import {
  difficultyMeta,
  formatDateTime,
  gradeTone,
  questionTypeLabel,
  scopeLabel,
  stemPreview,
} from './format';
import './questions.css';

/** 每道题的详情要单独取，限并发避免一次打开就打出几百个请求。 */
const DETAIL_CONCURRENCY = 5;

interface WrongBookEntry {
  item: SetItem;
  question: Question | null;
  detailError: string | null;
}

async function mapWithConcurrency<T, R>(
  values: readonly T[],
  limit: number,
  worker: (value: T) => Promise<R>,
): Promise<R[]> {
  const results = new Array<R>(values.length);
  let cursor = 0;
  const runners = Array.from({ length: Math.min(limit, values.length) }, async () => {
    while (cursor < values.length) {
      const index = cursor;
      cursor += 1;
      const value = values[index];
      if (value === undefined) continue;
      results[index] = await worker(value);
    }
  });
  await Promise.all(runners);
  return results;
}

/**
 * 错题本的数据加载：``GET /questions/my/set?kind=wrong`` 只返回题集条目，
 * 题干要按 question_id 逐条取 ``GET /questions/{id}``。
 *
 * 单题取详情失败**不拖垮整页**：题目可能已归档、或不再可见（404/403），
 * 条目本身仍应可移除，所以这里降级成一条 ``detailError``。
 */
async function loadWrongBook(): Promise<WrongBookEntry[]> {
  const list = await listMySet('wrong');
  return mapWithConcurrency(list.items, DETAIL_CONCURRENCY, async (item) => {
    try {
      const question = await getQuestion(item.question_id);
      return { item, question, detailError: null };
    } catch (error) {
      const detailError =
        error instanceof ApiError ? error.displayMessage : '题干加载失败。';
      return { item, question: null, detailError };
    }
  });
}

// --------------------------------------------------------------- 错题统计
// 后端 ``GET /questions/wrongbook/stats?days=N``（账号级只读聚合）：
// ``collected`` = 窗口内仍收录、``sold`` = 窗口内 E4/E5 通过推断的销号、
// ``sold_rate`` = sold / (collected + sold)、``daily`` = 按天曲线（UTC 自然日）。
// 404/403（老后端没有该路由 / 当前账号无权限）只降级成「统计不可用」，
// 不影响下面的错题列表。

const STATS_DAYS = 30;

interface WrongBookDailyPoint {
  date: string;
  collected: number;
  sold: number;
}

interface WrongBookStats {
  days: number;
  since: string;
  as_of: string;
  collected: number;
  collected_total: number;
  sold: number;
  sold_rate: number;
  daily: WrongBookDailyPoint[];
}

function getWrongBookStats(days: number): Promise<WrongBookStats> {
  return api.get<WrongBookStats>('/questions/wrongbook/stats', { query: { days } });
}

function formatSoldRate(rate: number): string {
  if (!Number.isFinite(rate)) return '—';
  return `${(Math.max(0, Math.min(1, rate)) * 100).toFixed(1)}%`;
}

/** 单根柱子的相对高度（0–100）；非零值至少 4%，避免「有一天但看不见」。 */
function barHeight(value: number, max: number): number {
  if (max <= 0 || value <= 0) return 0;
  return Math.max(4, Math.round((value / max) * 100));
}

/**
 * 顶部统计卡：今日新增 / 已销号 / 销号率 / 近 30 天曲线。
 *
 * 曲线不引入图表库：每天一列，两段 CSS 条形（收录 = 琥珀、销号 = 绿），
 * 柱高按窗口内单日最大值归一；``title`` 里有当天精确数字。
 */
function WrongBookStatsCard(): ReactElement {
  const stats = useAsyncData(() => getWrongBookStats(STATS_DAYS), []);
  const data = stats.data;
  const error = stats.error;
  const unavailable = error !== null && (error.status === 404 || error.status === 403);

  const daily = data?.daily ?? [];
  const lastPoint = daily.length > 0 ? daily[daily.length - 1] : undefined;
  const firstDate = daily.length > 0 ? daily[0]?.date : undefined;
  const todayCollected = lastPoint?.collected ?? 0;
  const maxDaily = daily.reduce(
    (max, point) => Math.max(max, point.collected, point.sold),
    0,
  );

  return (
    <section className="card" aria-label="错题统计">
      <div className="card__header">
        <h2 className="card__title">错题统计</h2>
        <div className="row">
          <span className="muted mono">GET /questions/wrongbook/stats?days={STATS_DAYS}</span>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={stats.reload}
            disabled={stats.loading}
          >
            {stats.loading ? '刷新中…' : '刷新'}
          </button>
        </div>
      </div>

      {stats.loading && data === null ? <LoadingBlock label="加载错题统计…" /> : null}

      {!stats.loading && error !== null && unavailable ? (
        <div className="notice notice--warn" role="status">
          <strong>统计不可用</strong>
          <span>{error.displayMessage}</span>
          <span className="muted">
            当前后端没有提供统计接口（404）或当前账号没有权限（403）；下面的错题列表不受影响。
          </span>
        </div>
      ) : null}

      {!stats.loading && error !== null && !unavailable ? (
        <div className="notice notice--danger" role="alert">
          <strong>错题统计加载失败</strong>
          <span>{error.displayMessage}</span>
          <div className="row">
            <button type="button" className="btn btn--ghost btn--sm" onClick={stats.reload}>
              重试
            </button>
          </div>
        </div>
      ) : null}

      {data !== null ? (
        <>
          <div className="grid-auto">
            <div className="stat">
              <span className="stat__value">{todayCollected}</span>
              <span className="stat__label">今日新增</span>
            </div>
            <div className="stat">
              <span className="stat__value">{data.sold}</span>
              <span className="stat__label">已销号（近 {data.days} 天）</span>
            </div>
            <div className="stat">
              <span className="stat__value">{formatSoldRate(data.sold_rate)}</span>
              <span className="stat__label">销号率</span>
            </div>
            <div className="stat">
              <span className="stat__value">{data.collected_total}</span>
              <span className="stat__label">当前错题总量</span>
            </div>
          </div>

          <div style={{ marginTop: 16 }}>
            <div
              className="row"
              style={{ justifyContent: 'space-between', marginBottom: 6, fontSize: '0.8rem' }}
            >
              <span className="muted">近 {data.days} 天曲线</span>
              <span className="muted">
                {firstDate ?? '—'} ~ {lastPoint?.date ?? '—'}（UTC 自然日）
              </span>
            </div>

            {daily.length === 0 ? (
              <p className="muted">暂无按天数据。</p>
            ) : (
              <>
                <div
                  role="img"
                  aria-label={`近 ${data.days} 天错题收录与销号曲线`}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-end',
                    gap: 2,
                    height: 96,
                    padding: '0 2px',
                    borderBottom: '1px solid var(--border-strong)',
                    background: 'var(--surface-2)',
                    borderRadius: 'var(--radius-sm)',
                  }}
                >
                  {daily.map((point) => (
                    <div
                      key={point.date}
                      title={`${point.date} · 收录 ${point.collected} · 销号 ${point.sold}`}
                      style={{
                        flex: '1 1 0',
                        minWidth: 2,
                        height: '100%',
                        display: 'flex',
                        flexDirection: 'column',
                        justifyContent: 'flex-end',
                        alignItems: 'stretch',
                        gap: 2,
                      }}
                    >
                      <span
                        style={{
                          display: 'block',
                          height: `${barHeight(point.collected, maxDaily)}%`,
                          background: 'var(--warn)',
                          borderRadius: '2px 2px 0 0',
                        }}
                      />
                      <span
                        style={{
                          display: 'block',
                          height: `${barHeight(point.sold, maxDaily)}%`,
                          background: 'var(--success)',
                          borderRadius: '2px 2px 0 0',
                        }}
                      />
                    </div>
                  ))}
                </div>
                <div
                  className="row"
                  style={{ gap: 14, marginTop: 6, fontSize: '0.76rem', color: 'var(--muted)' }}
                >
                  <span>
                    <span
                      style={{
                        display: 'inline-block',
                        width: 8,
                        height: 8,
                        borderRadius: 2,
                        background: 'var(--warn)',
                        marginRight: 4,
                      }}
                    />
                    收录
                  </span>
                  <span>
                    <span
                      style={{
                        display: 'inline-block',
                        width: 8,
                        height: 8,
                        borderRadius: 2,
                        background: 'var(--success)',
                        marginRight: 4,
                      }}
                    />
                    销号
                  </span>
                  <span>柱高按窗口内单日最大值归一</span>
                </div>
              </>
            )}
          </div>
        </>
      ) : null}
    </section>
  );
}

/**
 * ``/questions/wrongbook``——个人错题本。
 *
 * 列表：题干摘要 / 备注 / 加入时间 / 移除 / 进详情。
 * 另外提供「手动加入」：``POST /questions/my/set``（同一题重复加由后端去重）。
 */
export default function WrongBookPage(): ReactElement {
  const toast = useToast();
  const list = useAsyncData(loadWrongBook, []);

  const [removedItemIds, setRemovedItemIds] = useState<ReadonlySet<string>>(
    () => new Set<string>(),
  );
  const [removingItemId, setRemovingItemId] = useState<string | null>(null);

  const [manualQuestionId, setManualQuestionId] = useState('');
  const [manualNote, setManualNote] = useState('');
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);

  const entries = (list.data ?? []).filter(
    (entry) => !removedItemIds.has(entry.item.item_id),
  );
  const total = entries.length;

  async function handleRemove(entry: WrongBookEntry): Promise<void> {
    setRemovingItemId(entry.item.item_id);
    try {
      await removeMySetItem(entry.item.item_id);
      setRemovedItemIds((previous) => {
        const next = new Set(previous);
        next.add(entry.item.item_id);
        return next;
      });
      toast.success('已从错题本移除。');
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.displayMessage
          : error instanceof Error
            ? error.message
            : '移除失败，请稍后重试。';
      toast.error(message);
    } finally {
      setRemovingItemId(null);
    }
  }

  async function handleAdd(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setAddError(null);

    const questionId = manualQuestionId.trim();
    if (!isUuid(questionId)) {
      const message =
        'question_id 必须是 UUID（8-4-4-4-12，例如 3f1c2a9e-1b7d-4c3e-9a55-0d6f8b2c7e41），否则后端会返回 422。';
      setAddError(message);
      toast.error(message);
      return;
    }

    setAdding(true);
    try {
      await addMySetItem({
        questionId,
        kind: 'wrong',
        note: manualNote.trim() ? manualNote.trim() : null,
      });
      toast.success('已加入错题本。');
      setManualQuestionId('');
      setManualNote('');
      list.reload();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.displayMessage
          : error instanceof Error
            ? error.message
            : '加入错题本失败，请稍后重试。';
      setAddError(message);
      toast.error(message);
    } finally {
      setAdding(false);
    }
  }

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">错题本</h1>
          <p className="page__subtitle">
            个人题集按账号保存（不随 space 切换而消失）。条目只引用题目，题干实时从题库读取。
          </p>
        </div>
        <div className="row">
          <Link to="/questions" className="btn btn--ghost">
            ← 返回题库
          </Link>
          <Link to="/questions/import" className="btn btn--ghost">
            导入题目
          </Link>
          <Link to="/practice" className="btn btn--primary">
            去练习
          </Link>
        </div>
      </header>

      <WrongBookStatsCard />

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">手动加入错题</h2>
          <span className="muted">POST /questions/my/set</span>
        </div>
        <form className="q-form" onSubmit={handleAdd}>
          <div className="q-form__grid">
            <div className="field">
              <label htmlFor="q-wrong-question-id">question_id（UUID）</label>
              <input
                id="q-wrong-question-id"
                className="input mono"
                value={manualQuestionId}
                placeholder="3f1c2a9e-1b7d-4c3e-9a55-0d6f8b2c7e41"
                onChange={(event) => {
                  setManualQuestionId(event.target.value);
                  if (addError) setAddError(null);
                }}
                aria-invalid={addError !== null}
              />
            </div>
            <div className="field">
              <label htmlFor="q-wrong-note">备注（可选）</label>
              <input
                id="q-wrong-note"
                className="input"
                value={manualNote}
                maxLength={500}
                placeholder="例如：移项时符号搞反了"
                onChange={(event) => setManualNote(event.target.value)}
              />
            </div>
          </div>

          {addError ? (
            <p className="field__error" role="alert">
              {addError}
            </p>
          ) : null}

          <div className="row">
            <button type="submit" className="btn btn--primary" disabled={adding}>
              {adding ? '加入中…' : '加入错题本'}
            </button>
            <span className="muted">
              同一道题重复加入不会产生两条记录（后端按 user + question + kind 去重）。
            </span>
          </div>
        </form>
      </section>

      <section className="card card--flush">
        <div className="q-list__head">
          <span>
            错题 <strong>{total}</strong> 条
            {list.loading && list.data !== null ? ' · 刷新中…' : ''}
          </span>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={list.reload}
            disabled={list.loading}
          >
            刷新
          </button>
        </div>

        {list.loading && list.data === null ? <LoadingBlock label="加载错题本…" /> : null}

        {!list.loading && list.error ? (
          <div className="q-list__state">
            <ErrorState
              error={list.error}
              title="错题本加载失败"
              onRetry={list.reload}
              hint="GET /questions/my/set 需要登录态；403 多为会话/权限问题，422 多为参数不合法。"
            />
          </div>
        ) : null}

        {!list.loading && !list.error && total === 0 ? (
          <EmptyState
            glyph="📕"
            title="错题本还是空的"
            description="练习时答错的题可以收进这里，方便集中复盘；也可以在上方手动填 question_id 加入。"
            action={
              <div className="row">
                <Link to="/practice" className="btn btn--primary btn--sm">
                  去练习
                </Link>
                <Link to="/questions" className="btn btn--ghost btn--sm">
                  浏览题库
                </Link>
              </div>
            }
          />
        ) : null}

        {total > 0 ? (
          <ul className="q-list">
            {entries.map((entry) => {
              const { item, question } = entry;
              const difficulty = question ? difficultyMeta(question.difficulty) : null;
              return (
                <li key={item.item_id} className="q-row">
                  <div className="q-row__main">
                    {question ? (
                      <>
                        <div className="row">
                          <span className="badge badge--outline">{scopeLabel(question.scope)}</span>
                          <span className="badge badge--violet">
                            {questionTypeLabel(question.question_type)}
                          </span>
                          <span className={`badge badge--${gradeTone(question.quality_grade)}`}>
                            {question.quality_grade} 级
                          </span>
                          {difficulty ? (
                            <span className={`badge badge--${difficulty.tone}`}>
                              {difficulty.label}
                            </span>
                          ) : null}
                          <span className="badge badge--amber badge--sm">错题</span>
                        </div>
                        <Link
                          to={`/questions/${encodeURIComponent(item.question_id)}`}
                          className="q-row__stem"
                        >
                          {stemPreview(question.stem)}
                        </Link>
                        <p className="q-row__meta">
                          {question.stage_tag} · {question.subject} · 知识点{' '}
                          {question.knowledge_point_ids.length} 个
                        </p>
                      </>
                    ) : (
                      <>
                        <div className="row">
                          <span className="badge badge--amber badge--sm">题干不可用</span>
                          <span className="mono muted">{item.question_id}</span>
                        </div>
                        <p className="q-row__meta">
                          {entry.detailError ?? '题目已归档或不在当前可见范围内。'}
                        </p>
                      </>
                    )}

                    {item.note ? (
                      <p className="q-wrong__note">备注：{item.note}</p>
                    ) : (
                      <p className="q-row__meta muted">未写备注</p>
                    )}

                    <p className="q-wrong__time">
                      加入于 {formatDateTime(item.created_at)}
                      {item.updated_at !== item.created_at
                        ? ` · 更新于 ${formatDateTime(item.updated_at)}`
                        : ''}
                    </p>
                  </div>

                  <div className="q-row__actions">
                    {question ? (
                      <Link
                        to={`/questions/${encodeURIComponent(item.question_id)}`}
                        className="btn btn--ghost btn--sm"
                      >
                        详情
                      </Link>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn--danger btn--sm"
                      disabled={removingItemId === item.item_id}
                      onClick={() => {
                        void handleRemove(entry);
                      }}
                    >
                      {removingItemId === item.item_id ? '移除中…' : '移除'}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}
      </section>
    </div>
  );
}