import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { listQuestions } from './api';
import {
  difficultyMeta,
  gradeTone,
  questionTypeLabel,
  scopeLabel,
  stemPreview,
} from './format';
import './questions.css';

const PAGE_SIZE = 20;

export default function QuestionListPage(): ReactElement {
  const { currentSpaceId } = useAuth();

  const [keyword, setKeyword] = useState('');
  const [appliedQuery, setAppliedQuery] = useState('');
  const [scope, setScope] = useState('');
  const [page, setPage] = useState(0);

  const offset = page * PAGE_SIZE;
  const list = useAsyncData(
    () =>
      listQuestions({
        q: appliedQuery,
        scope: scope || null,
        limit: PAGE_SIZE,
        offset,
      }),
    [currentSpaceId, appliedQuery, scope, offset],
  );

  const questions = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const handleSearch = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    setAppliedQuery(keyword.trim());
    setPage(0);
  };

  const handleReset = (): void => {
    setKeyword('');
    setAppliedQuery('');
    setScope('');
    setPage(0);
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">题库</h1>
          <p className="page__subtitle">
            公共题按学段隔离、空间题按 space 隔离、个人题只看本人 —— 过滤由后端完成。
          </p>
        </div>
        <div className="row">
          <Link to="/questions/wrongbook" className="btn btn--ghost">
            错题本
          </Link>
          <Link to="/questions/import" className="btn btn--ghost">
            导入题目
          </Link>
          <Link to="/practice" className="btn btn--primary">
            开始练习
          </Link>
        </div>
      </header>

      <form className="q-toolbar card" onSubmit={handleSearch}>
        <div className="q-toolbar__search">
          <input
            className="input"
            type="search"
            placeholder="搜索题干关键词…"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
            aria-label="搜索题干关键词"
          />
        </div>
        <select
          className="select q-toolbar__scope"
          value={scope}
          onChange={(event) => {
            setScope(event.target.value);
            setPage(0);
          }}
          aria-label="题目范围"
        >
          <option value="">全部范围</option>
          <option value="public">公共题</option>
          <option value="space">空间题</option>
          <option value="personal">我的题</option>
        </select>
        <button type="submit" className="btn btn--primary" disabled={list.loading}>
          查询
        </button>
        <button type="button" className="btn btn--ghost" onClick={handleReset}>
          重置
        </button>
      </form>

      <section className="card card--flush">
        <div className="q-list__head">
          <span>
            共 <strong>{total}</strong> 道题
            {appliedQuery ? ` · 关键词「${appliedQuery}」` : ''}
          </span>
          <span className="muted">
            第 {page + 1} / {pageCount} 页
          </span>
        </div>

        {list.loading ? <LoadingBlock label="加载题目…" /> : null}

        {!list.loading && list.error ? (
          <div className="q-list__state">
            <ErrorState
              error={list.error}
              title="题目列表加载失败"
              onRetry={list.reload}
              hint="GET /questions/ 需要 space 上下文；请确认已选择空间。"
            />
          </div>
        ) : null}

        {!list.loading && !list.error && questions.length === 0 ? (
          <EmptyState
            glyph="📚"
            title={appliedQuery || scope ? '没有匹配的题目' : '题库还是空的'}
            description={
              appliedQuery || scope
                ? '换个关键词或范围再试。'
                : '题库为空。可以先用后端导入接口 / 空间导入功能灌一批题。'
            }
            action={
              appliedQuery || scope ? (
                <button type="button" className="btn btn--ghost btn--sm" onClick={handleReset}>
                  清空筛选
                </button>
              ) : null
            }
          />
        ) : null}

        {questions.length > 0 ? (
          <ul className="q-list">
            {questions.map((question) => {
              const difficulty = difficultyMeta(question.difficulty);
              return (
                <li key={question.question_id} className="q-row">
                  <div className="q-row__main">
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
                    </div>
                    <Link to={`/questions/${question.question_id}`} className="q-row__stem">
                      {stemPreview(question.stem)}
                    </Link>
                    <p className="q-row__meta">
                      v{question.version} · {question.stage_tag} · {question.subject} · 知识点{' '}
                      {question.knowledge_point_ids.length} 个
                    </p>
                  </div>
                  <div className="q-row__actions">
                    <Link
                      to={`/practice?questionId=${encodeURIComponent(question.question_id)}`}
                      className="btn btn--ghost btn--sm"
                    >
                      练习
                    </Link>
                    <Link
                      to={`/questions/${question.question_id}`}
                      className="btn btn--ghost btn--sm"
                    >
                      详情
                    </Link>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}

        {total > PAGE_SIZE ? (
          <div className="q-pager">
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={page === 0 || list.loading}
              onClick={() => setPage((current) => Math.max(0, current - 1))}
            >
              上一页
            </button>
            <span className="muted">
              {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} / {total}
            </span>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={page + 1 >= pageCount || list.loading}
              onClick={() => setPage((current) => current + 1)}
            >
              下一页
            </button>
          </div>
        ) : null}
      </section>
    </div>
  );
}