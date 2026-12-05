import { useEffect, useMemo, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { ApiError } from '../../kernel/api/client';
import { useToast } from '../../kernel/ui/Toast';
import { createUuid } from '../../kernel/utils/uuid';
import { importQuestions } from './api';
import type { ImportItemResult, ImportRawItem, ImportResult } from './api';
import {
  buildSingleImportItem,
  EMPTY_SINGLE_FORM,
  parseImportJson,
  QUESTION_TYPE_OPTIONS,
} from './importPayload';
import type { SingleQuestionFormState } from './importPayload';
import { stemPreview } from './format';
import './questions.css';

type ImportMode = 'single' | 'batch';

/** 全部成功时自动回题库列表的等待时间（给用户看一眼明细）。 */
const REDIRECT_DELAY_MS = 2400;

const SAMPLE_BATCH_JSON = `[
  {
    "subject": "math",
    "question_type": "choice",
    "stem": "计算 (-3) + 5 的结果。",
    "options": ["A. -2", "B. 2", "C. 8", "D. -8"],
    "answer": { "value": "B" },
    "stage_tag": "middle"
  }
]`;

function statusMeta(status: ImportItemResult['status']): { label: string; tone: string } {
  if (status === 'created') return { label: '新增成功', tone: 'emerald' };
  if (status === 'duplicate') return { label: '幂等跳过', tone: 'amber' };
  return { label: '导入失败', tone: 'slate' };
}

/**
 * ``/questions/import``——题目导入。
 *
 * 两种输入：
 * 1. 单题表单（题干 / 选项 / 答案 / 学科 / 学段 / 知识点）；
 * 2. 批量 JSON（单题对象、对象数组、``{items:[...]}`` 信封皆可）。
 *
 * 统一走 ``POST /questions/import`` 的信封形态，只发**一次**请求：后端逐条隔离，
 * 一条坏数据不会中断整批；返回的 created / duplicate / failed 明细逐条展示。
 * ``idempotency_key`` 由页面生成并展示，重复提交会命中 ``duplicate``（幂等标记）。
 * 全部成功时自动跳回题库列表（可点「留在本页」取消）。
 */
export default function QuestionImportPage(): ReactElement {
  const toast = useToast();
  const navigate = useNavigate();

  const [mode, setMode] = useState<ImportMode>('single');
  const [form, setForm] = useState<SingleQuestionFormState>(EMPTY_SINGLE_FORM);
  const [batchText, setBatchText] = useState('');
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => createUuid());

  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [submittedItems, setSubmittedItems] = useState<readonly ImportRawItem[]>([]);
  const [submittedKey, setSubmittedKey] = useState<string | null>(null);
  const [stayOnPage, setStayOnPage] = useState(false);

  // 粘贴即校验，但空文本不报错（避免一进页面就红字）。
  const parsedBatch = useMemo(
    () => (batchText.trim() ? parseImportJson(batchText) : { items: null, error: null }),
    [batchText],
  );

  const batchCount = parsedBatch.items?.length ?? 0;
  const allSucceeded =
    result !== null &&
    result.failed === 0 &&
    result.created + result.duplicate > 0 &&
    !stayOnPage;

  useEffect(() => {
    if (!allSucceeded) return undefined;
    const timer = window.setTimeout(() => navigate('/questions'), REDIRECT_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [allSucceeded, navigate]);

  function patchForm(patch: Partial<SingleQuestionFormState>): void {
    setForm((previous) => ({ ...previous, ...patch }));
    if (formError) setFormError(null);
  }

  function switchMode(next: ImportMode): void {
    setMode(next);
    setFormError(null);
    setResult(null);
    setSubmittedItems([]);
    setSubmittedKey(null);
    setStayOnPage(false);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setFormError(null);
    setResult(null);
    setStayOnPage(false);

    const key = idempotencyKey.trim() ? idempotencyKey.trim() : null;
    let items: ImportRawItem[];

    if (mode === 'single') {
      const built = buildSingleImportItem(form, key);
      if (!built.item) {
        const message = built.error ?? '表单填写有误。';
        setFormError(message);
        toast.error(message);
        return;
      }
      items = [built.item];
    } else {
      const parsed = parseImportJson(batchText);
      if (!parsed.items) {
        const message = parsed.error ?? 'JSON 格式有误。';
        setFormError(message);
        toast.error(message);
        return;
      }
      items = parsed.items;
    }

    setSubmitting(true);
    try {
      const response = await importQuestions(items, key);
      setSubmittedItems(items);
      setSubmittedKey(key);
      setResult(response);

      const summary =
        `导入完成：新增 ${response.created}、幂等跳过 ${response.duplicate}、` +
        `失败 ${response.failed}。`;
      if (response.failed > 0 && response.created === 0 && response.duplicate === 0) {
        toast.error(summary);
      } else if (response.failed > 0) {
        toast.info(summary);
      } else {
        toast.success(summary);
      }
    } catch (error) {
      // 403 / 422 等 API 错误：``displayMessage`` 里带 code（422 还带字段明细）。
      const message =
        error instanceof ApiError
          ? error.displayMessage
          : error instanceof Error
            ? error.message
            : '导入失败，请稍后重试。';
      setFormError(message);
      toast.error(message);
    } finally {
      setSubmitting(false);
    }
  }

  const submitLabel =
    mode === 'single' ? '导入这道题' : `导入 ${batchCount} 道题`;

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">导入题目</h1>
          <p className="page__subtitle">
            单题表单或批量 JSON 都走同一个导入接口；后端逐条校验，一条失败不影响其余条目。
          </p>
        </div>
        <div className="row">
          <Link to="/questions" className="btn btn--ghost">
            ← 返回题库
          </Link>
          <Link to="/questions/wrongbook" className="btn btn--ghost">
            错题本
          </Link>
        </div>
      </header>

      <div className="q-tabs" role="tablist" aria-label="导入方式">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'single'}
          className={`q-tab${mode === 'single' ? ' q-tab--active' : ''}`}
          onClick={() => switchMode('single')}
        >
          单题表单
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'batch'}
          className={`q-tab${mode === 'batch' ? ' q-tab--active' : ''}`}
          onClick={() => switchMode('batch')}
        >
          批量 JSON
        </button>
      </div>

      <form className="card q-form" onSubmit={handleSubmit}>
        {mode === 'single' ? (
          <div className="q-form__grid">
            <div className="field field--full">
              <label htmlFor="q-import-stem">题干（必填）</label>
              <textarea
                id="q-import-stem"
                className="textarea"
                rows={4}
                value={form.stem}
                placeholder="例如：计算 (-3) + 5 的结果。"
                onChange={(event) => patchForm({ stem: event.target.value })}
                aria-invalid={formError !== null && !form.stem.trim()}
              />
              <p className="field__hint">支持多行与 LaTeX 原文；保存后详情页按原文展示。</p>
            </div>

            <div className="field">
              <label htmlFor="q-import-options">选项（每行一个，可空）</label>
              <textarea
                id="q-import-options"
                className="textarea"
                rows={4}
                value={form.options}
                placeholder={'A. -2\nB. 2\nC. 8\nD. -8'}
                onChange={(event) => patchForm({ options: event.target.value })}
              />
              <p className="field__hint">
                「A. 文本」「A、文本」「A: 文本」会拆成选项键 + 内容，其余行原样保存。
              </p>
            </div>

            <div className="field">
              <label htmlFor="q-import-answer">答案（可空）</label>
              <input
                id="q-import-answer"
                className="input"
                value={form.answer}
                placeholder="例如 B；多选写 A,B"
                onChange={(event) => patchForm({ answer: event.target.value })}
              />
              <p className="field__hint">
                单个值存为 <code>{'{value}'}</code>，逗号分隔存为 <code>{'{values}'}</code>。
              </p>
            </div>

            <div className="field">
              <label htmlFor="q-import-subject">学科（必填）</label>
              <input
                id="q-import-subject"
                className="input"
                value={form.subject}
                placeholder="math"
                onChange={(event) => patchForm({ subject: event.target.value })}
              />
            </div>

            <div className="field">
              <label htmlFor="q-import-stage">学段（可空，默认当前 space 学段）</label>
              <input
                id="q-import-stage"
                className="input"
                value={form.stageTag}
                placeholder="middle"
                onChange={(event) => patchForm({ stageTag: event.target.value })}
              />
              <p className="field__hint">小写字母/数字/下划线，2–32 字符；留空由后端补当前学段。</p>
            </div>

            <div className="field">
              <label htmlFor="q-import-type">题型</label>
              <select
                id="q-import-type"
                className="select"
                value={form.questionType}
                onChange={(event) => patchForm({ questionType: event.target.value })}
              >
                {QUESTION_TYPE_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="field field--full">
              <label htmlFor="q-import-kp">知识点 id（逗号分隔，可空）</label>
              <input
                id="q-import-kp"
                className="input mono"
                value={form.knowledgePoints}
                placeholder="8f14e45f-ea2b-4b3d-9d1a-2f6c7d8e9a01, ..."
                onChange={(event) => patchForm({ knowledgePoints: event.target.value })}
              />
              <p className="field__hint">
                只接受 UUID；非 UUID 会在本地拦下（后端会回 422 invalid_knowledge_point_id）。
              </p>
            </div>
          </div>
        ) : (
          <div className="field">
            <label htmlFor="q-import-json">批量 JSON</label>
            <textarea
              id="q-import-json"
              className="textarea mono q-import__json"
              rows={14}
              value={batchText}
              placeholder={SAMPLE_BATCH_JSON}
              onChange={(event) => {
                setBatchText(event.target.value);
                if (formError) setFormError(null);
              }}
              aria-describedby="q-import-json-hint"
            />
            <p id="q-import-json-hint" className="field__hint">
              支持单题对象、对象数组，以及 <code>{'{items:[...]}'}</code> 信封；信封键取下方
              幂等键。字段名与后端 <code>ImportItemIn</code> 一致（scope / stem / options /
              answer / subject / stage_tag / question_type / knowledge_point_ids /
              difficulty）。
            </p>
            {batchText.trim() ? (
              parsedBatch.items ? (
                <p className="field__hint">
                  已解析 <strong>{parsedBatch.items.length}</strong> 道题，可以提交。
                </p>
              ) : (
                <p className="field__error" role="alert">
                  JSON 校验失败：{parsedBatch.error}
                </p>
              )
            ) : null}
          </div>
        )}

        <div className="field">
          <label htmlFor="q-import-idem">幂等键 idempotency_key</label>
          <div className="row">
            <input
              id="q-import-idem"
              className="input mono"
              value={idempotencyKey}
              onChange={(event) => setIdempotencyKey(event.target.value)}
            />
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => setIdempotencyKey(createUuid())}
            >
              重新生成
            </button>
          </div>
          <p className="field__hint">
            同一幂等键重复提交时后端按幂等返回 duplicate（不重复建题，明细里会标「幂等跳过」）。
            批量条目自带的 idempotency_key 优先于信封键。
          </p>
        </div>

        {formError ? (
          <p className="field__error" role="alert">
            {formError}
          </p>
        ) : null}

        <div className="q-form__actions">
          <button type="submit" className="btn btn--primary" disabled={submitting}>
            {submitting ? '提交中…' : submitLabel}
          </button>
          <span className="muted">
            POST /questions/import · 提交后逐条返回 created / duplicate / failed
          </span>
        </div>
      </form>

      {result ? (
        <section className="card" aria-live="polite">
          <div className="card__header">
            <h2 className="card__title">导入结果</h2>
            <div className="q-import__summary">
              <span className="badge badge--emerald">新增 {result.created}</span>
              <span className="badge badge--amber">幂等跳过 {result.duplicate}</span>
              <span
                className={
                  result.failed > 0 ? 'badge badge--slate' : 'badge badge--outline'
                }
              >
                失败 {result.failed}
              </span>
            </div>
          </div>

          <p className="muted mono">
            幂等键：{submittedKey ?? '（未使用）'} · 共 {result.items.length} 条明细
          </p>

          {allSucceeded ? (
            <div className="notice notice--success" role="status">
              <p>
                全部提交成功，{Math.round(REDIRECT_DELAY_MS / 1000)} 秒后自动返回题库列表。
              </p>
              <div className="row">
                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={() => navigate('/questions')}
                >
                  立即返回题库
                </button>
                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  onClick={() => setStayOnPage(true)}
                >
                  留在本页
                </button>
              </div>
            </div>
          ) : null}

          <ul className="q-import__items">
            {result.items.map((entry) => {
              const meta = statusMeta(entry.status);
              const raw = submittedItems[entry.index];
              const stem =
                raw && typeof raw['stem'] === 'string' ? stemPreview(raw['stem']) : null;
              return (
                <li
                  key={`${entry.index}-${entry.status}`}
                  className={`q-import__item${
                    entry.status === 'failed' ? ' q-import__item--failed' : ''
                  }`}
                >
                  <span className="q-import__index mono">#{entry.index + 1}</span>
                  <div className="q-import__body">
                    <div className="row">
                      <span className={`badge badge--${meta.tone} badge--sm`}>{meta.label}</span>
                      {entry.status === 'duplicate' ? (
                        <span className="badge badge--outline badge--sm">
                          幂等命中（题目已存在）
                        </span>
                      ) : null}
                      {entry.question_id ? (
                        <Link
                          to={`/questions/${encodeURIComponent(entry.question_id)}`}
                          className="mono q-import__qid"
                        >
                          {entry.question_id}
                        </Link>
                      ) : null}
                    </div>
                    {stem ? <p className="q-import__stem">{stem}</p> : null}
                    {entry.error ? (
                      <p className="q-import__error">错误：{entry.error}</p>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>

          <div className="q-form__actions">
            <Link to="/questions" className="btn btn--ghost btn--sm">
              返回题库列表
            </Link>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => {
                setResult(null);
                setSubmittedItems([]);
                setSubmittedKey(null);
                setStayOnPage(false);
              }}
            >
              继续导入
            </button>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => setIdempotencyKey(createUuid())}
            >
              换一个幂等键
            </button>
          </div>
        </section>
      ) : null}
    </div>
  );
}