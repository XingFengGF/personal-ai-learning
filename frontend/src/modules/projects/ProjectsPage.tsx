import { useMemo, useRef, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { createProject, listProjects } from './api';
import {
  clampRatio,
  describeError,
  formatCounts,
  formatDate,
  formatPercent,
  githubUrlError,
  projectStatusMeta,
  projectTypeMeta,
  PROJECT_STATUS_OPTIONS,
  PROJECT_TYPE_FILTER_OPTIONS,
  PROJECT_TYPE_OPTIONS,
} from './format';
import './projects.css';

/**
 * ``/projects``：项目列表 + 新建表单。
 *
 * 数据流：
 * - ``GET /projects?status=&project_type=``（筛选走服务端，列表只取前 100 条）；
 * - ``POST /projects``（初始状态恒为 ``active``，标题必填、仓库地址可选）。
 *
 * 三态：加载中 / 加载失败（带 code、可重试）/ 空列表（按是否有筛选给两种文案）。
 */
export default function ProjectsPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const toast = useToast();

  const [statusFilter, setStatusFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('');

  const projects = useAsyncData(
    () =>
      listProjects({
        status: statusFilter || null,
        project_type: typeFilter || null,
        limit: 100,
      }),
    [currentSpaceId, statusFilter, typeFilter],
  );

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [projectType, setProjectType] = useState('course_project');
  const [githubUrl, setGithubUrl] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const titleRef = useRef<HTMLInputElement | null>(null);
  const formRef = useRef<HTMLFormElement | null>(null);

  const items = projects.data?.items ?? [];
  const total = projects.data?.total ?? 0;
  const filtering = statusFilter !== '' || typeFilter !== '';

  /** 顶部统计：只用当前返回的这一页算，不额外发请求。 */
  const stats = useMemo(() => {
    let active = 0;
    let completed = 0;
    let milestonesTotal = 0;
    let milestonesCompleted = 0;
    for (const item of items) {
      if (item.status === 'active') active += 1;
      if (item.status === 'completed') completed += 1;
      milestonesTotal += item.milestones_total;
      milestonesCompleted += item.milestones_completed;
    }
    return { active, completed, milestonesTotal, milestonesCompleted };
  }, [items]);

  const handleCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      toast.error('项目标题不能为空');
      return;
    }
    const urlError = githubUrlError(githubUrl);
    if (urlError) {
      toast.error(urlError);
      return;
    }
    setSubmitting(true);
    try {
      await createProject({
        title: cleanTitle,
        description: description.trim() ? description.trim() : null,
        project_type: projectType,
        github_url: githubUrl.trim() ? githubUrl.trim() : null,
      });
      toast.success(`项目「${cleanTitle}」已创建`);
      setTitle('');
      setDescription('');
      setGithubUrl('');
      setProjectType('course_project');
      // 新建后若当前筛选会把新项目藏起来，提示用户清空筛选。
      if (filtering) toast.info('已创建，但当前筛选可能不包含它');
      projects.reload();
    } catch (error) {
      // 422：Pydantic 校验失败，toast 里带后端 code 与字段明细。
      toast.error(describeError(error, '创建项目失败'));
    } finally {
      setSubmitting(false);
    }
  };

  const focusCreateForm = (): void => {
    formRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    titleRef.current?.focus();
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">项目实践</h1>
          <p className="page__subtitle">
            用一个项目把「学到的」变成「做出来的」：拆里程碑、逐个交付、完成时记录 E6
            证据。写操作只有项目创建者（或平台管理员）可以执行。
          </p>
        </div>
        <div className="row">
          <button type="button" className="btn btn--ghost" onClick={projects.reload}>
            刷新
          </button>
          <button type="button" className="btn btn--primary" onClick={focusCreateForm}>
            新建项目
          </button>
        </div>
      </header>

      <section className="card pj-stats" aria-label="项目统计">
        <div className="pj-stat">
          <span className="pj-stat__value">{total}</span>
          <span className="pj-stat__label">项目</span>
        </div>
        <div className="pj-stat">
          <span className="pj-stat__value">{stats.active}</span>
          <span className="pj-stat__label">进行中</span>
        </div>
        <div className="pj-stat">
          <span className="pj-stat__value">{stats.completed}</span>
          <span className="pj-stat__label">已完成</span>
        </div>
        <div className="pj-stat">
          <span className="pj-stat__value">
            {formatCounts(stats.milestonesCompleted, stats.milestonesTotal)}
          </span>
          <span className="pj-stat__label">里程碑完成</span>
        </div>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">新建项目</h2>
          <span className="muted">POST /projects</span>
        </div>
        <form ref={formRef} className="pj-form" onSubmit={(event) => void handleCreate(event)}>
          <div className="field pj-form__wide">
            <label htmlFor="pj-create-title">标题</label>
            <input
              id="pj-create-title"
              ref={titleRef}
              className="input"
              placeholder="例如：用 TypeScript 重写个人博客"
              value={title}
              maxLength={200}
              disabled={submitting}
              onChange={(event) => setTitle(event.target.value)}
            />
            <span className="field__hint">必填，最长 200 字符。</span>
          </div>

          <div className="field">
            <label htmlFor="pj-create-type">项目类型</label>
            <select
              id="pj-create-type"
              className="select"
              value={projectType}
              disabled={submitting}
              onChange={(event) => setProjectType(event.target.value)}
            >
              {PROJECT_TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="pj-create-repo">仓库地址（可选）</label>
            <input
              id="pj-create-repo"
              className="input"
              placeholder="https://github.com/you/repo 或 git@github.com:you/repo.git"
              value={githubUrl}
              maxLength={500}
              disabled={submitting}
              onChange={(event) => setGithubUrl(event.target.value)}
            />
            <span className="field__hint">支持 http(s)://、git@、ssh://；最长 500 字符。</span>
          </div>

          <div className="field pj-form__wide">
            <label htmlFor="pj-create-desc">描述</label>
            <textarea
              id="pj-create-desc"
              className="textarea pj-textarea"
              placeholder="这个项目要解决什么问题？交付标准是什么？"
              value={description}
              maxLength={8000}
              disabled={submitting}
              onChange={(event) => setDescription(event.target.value)}
            />
          </div>

          <div className="pj-form__actions">
            <button
              type="submit"
              className="btn btn--primary"
              disabled={submitting || !title.trim()}
            >
              {submitting ? '创建中…' : '创建项目'}
            </button>
            <span className="muted pj-form__hint">
              创建后状态为「进行中」，可在详情页标记完成或归档。
            </span>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">项目列表</h2>
          <div className="row">
            <span className="muted">共 {total} 个</span>
            <select
              className="select pj-filter"
              value={statusFilter}
              aria-label="按状态筛选项目"
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              {PROJECT_STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <select
              className="select pj-filter"
              value={typeFilter}
              aria-label="按类型筛选项目"
              onChange={(event) => setTypeFilter(event.target.value)}
            >
              {PROJECT_TYPE_FILTER_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {projects.loading ? <LoadingBlock label="加载项目…" /> : null}

        {!projects.loading && projects.error ? (
          <ErrorState
            error={projects.error}
            title="项目列表加载失败"
            onRetry={projects.reload}
            hint="GET /projects 需要 space 与用户身份；非管理员只能看到自己创建的项目。"
          />
        ) : null}

        {!projects.loading && !projects.error && items.length === 0 && !filtering ? (
          <EmptyState
            glyph="🧱"
            title="还没有项目"
            description="把最近想做的实践落成一个项目：写清标题与交付标准，再拆成可完成的里程碑。"
            action={
              <button type="button" className="btn btn--primary btn--sm" onClick={focusCreateForm}>
                创建第一个项目
              </button>
            }
          />
        ) : null}

        {!projects.loading && !projects.error && items.length === 0 && filtering ? (
          <EmptyState
            compact
            glyph="🔍"
            title="当前筛选下没有项目"
            description="换个状态 / 类型，或清空筛选看全部。"
            action={
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={() => {
                  setStatusFilter('');
                  setTypeFilter('');
                }}
              >
                清空筛选
              </button>
            }
          />
        ) : null}

        {items.length > 0 ? (
          <ul className="pj-list">
            {items.map((project) => {
              const status = projectStatusMeta(project.status);
              const type = projectTypeMeta(project.project_type);
              const ratio = clampRatio(project.progress);
              return (
                <li key={project.id} className="pj-item">
                  <div className="pj-item__head">
                    <div className="pj-item__main">
                      <div className="row">
                        <span className={`badge badge--${status.tone} badge--sm`}>
                          {status.label}
                        </span>
                        <Link className="pj-item__title" to={`/projects/${project.id}`}>
                          {project.title}
                        </Link>
                        <span className={`badge badge--${type.tone} badge--sm`}>
                          {type.label}
                        </span>
                      </div>

                      {project.description ? (
                        <p className="pj-item__desc">{project.description}</p>
                      ) : null}

                      <p className="pj-item__meta">
                        创建 {formatDate(project.created_at)} · 开始{' '}
                        {formatDate(project.started_at)}
                        {project.completed_at
                          ? ` · 完成 ${formatDate(project.completed_at)}`
                          : ''}
                      </p>

                      {project.github_url ? (
                        <a
                          className="pj-item__repo"
                          href={project.github_url}
                          target="_blank"
                          rel="noreferrer"
                          title={project.github_url}
                        >
                          🔗 {project.github_url}
                        </a>
                      ) : null}
                    </div>

                    <Link className="btn btn--ghost btn--sm" to={`/projects/${project.id}`}>
                      查看详情
                    </Link>
                  </div>

                  <div className="pj-progress">
                    <span
                      className="pj-progress__track"
                      role="progressbar"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={Math.round(ratio * 100)}
                      aria-label="里程碑完成度"
                    >
                      <span
                        className="pj-progress__fill"
                        style={{ width: `${Math.round(ratio * 100)}%` }}
                      />
                    </span>
                    <span className="pj-progress__meta">
                      {formatPercent(ratio)} · 里程碑{' '}
                      {formatCounts(project.milestones_completed, project.milestones_total)}
                    </span>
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