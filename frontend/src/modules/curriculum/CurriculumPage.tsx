/**
 * 「从零学一个新主题」页面。
 *
 * 流程刻意做成四步可见：建主题 → 生成大纲 → 写入知识图谱 → 看学习顺序。
 * 每一步都能单独失败并单独重试，因为模型产出不可用是常态而不是异常。
 */
import { useCallback, useEffect, useState, type ReactElement } from 'react';

import { ApiError } from '../../kernel/api/client';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import {
  createTopic,
  fetchStudyPath,
  generateOutline,
  listTopics,
  materializeTopic,
  type CurriculumTopic,
  type Outline,
  type StudyPath,
} from './api';
import './curriculum.css';

const DEFAULT_STAGE = 'college';
const DEFAULT_SUBJECT = 'general';

export default function CurriculumPage(): ReactElement {
  const toast = useToast();
  const [topics, setTopics] = useState<CurriculumTopic[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [goal, setGoal] = useState('');
  const [active, setActive] = useState<CurriculumTopic | null>(null);
  const [outline, setOutline] = useState<Outline | null>(null);
  const [path, setPath] = useState<StudyPath | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const result = await listTopics();
      setTopics(result.items);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const onCreate = async (): Promise<void> => {
    const trimmed = title.trim();
    if (!trimmed) {
      toast.error('先输入一个学习主题');
      return;
    }
    setBusy('create');
    try {
      const topic = await createTopic({
        title: trimmed,
        stage_tag: DEFAULT_STAGE,
        subject: DEFAULT_SUBJECT,
        goal: goal.trim() || null,
      });
      setTitle('');
      setGoal('');
      setActive(topic);
      setOutline(null);
      setPath(null);
      toast.success('主题已创建');
      await refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const onGenerate = async (topic: CurriculumTopic): Promise<void> => {
    setBusy('generate');
    setActive(topic);
    setPath(null);
    try {
      const result = await generateOutline(topic.id);
      setOutline(result);
      toast.success(`已生成 ${result.nodes.length} 个知识点`);
      await refresh();
    } catch (error) {
      setOutline(null);
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const onMaterialize = async (topic: CurriculumTopic): Promise<void> => {
    setBusy('materialize');
    try {
      const result = await materializeTopic(topic.id);
      toast.success(
        `已写入 ${result.nodes_written} 个知识点、${result.edges_written} 条前置关系`,
      );
      await refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const onShowPath = async (topic: CurriculumTopic): Promise<void> => {
    setBusy('path');
    try {
      setPath(await fetchStudyPath(topic.id));
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="curriculum">
      <header className="curriculum__head">
        <h1>从零学一个新主题</h1>
        <p className="curriculum__lede">
          输入任何你想学的东西，系统会拆成一张概念图，并排出「先学什么、再学什么」。
        </p>
      </header>

      <div className="curriculum__form">
        <input
          className="curriculum__input"
          placeholder="例如：傅里叶变换 / 日本战国史 / Kubernetes 网络"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') void onCreate();
          }}
        />
        <input
          className="curriculum__input"
          placeholder="可选：你想达到什么程度"
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
        />
        <button
          type="button"
          className="curriculum__btn"
          disabled={busy === 'create'}
          onClick={() => void onCreate()}
        >
          {busy === 'create' ? '创建中…' : '创建主题'}
        </button>
      </div>

      {loading ? (
        <LoadingBlock label="正在读取主题…" />
      ) : topics.length === 0 ? (
        <EmptyState
          title="还没有学习主题"
          description="在上面输入一个你想学的主题，系统会帮你拆成从零开始的路线。"
          glyph="🧭"
        />
      ) : (
        <ul className="curriculum__list">
          {topics.map((topic) => (
            <li key={topic.id} className="curriculum__item">
              <div className="curriculum__item-main">
                <strong>{topic.title}</strong>
                <span className={`curriculum__status curriculum__status--${topic.status}`}>
                  {statusLabel(topic.status)}
                </span>
                {topic.error ? (
                  <span className="curriculum__error" title={topic.error}>
                    {topic.error.slice(0, 60)}
                  </span>
                ) : null}
              </div>
              <div className="curriculum__actions">
                <button
                  type="button"
                  className="curriculum__btn curriculum__btn--ghost"
                  disabled={busy !== null}
                  onClick={() => void onGenerate(topic)}
                >
                  生成大纲
                </button>
                <button
                  type="button"
                  className="curriculum__btn curriculum__btn--ghost"
                  disabled={busy !== null || topic.status === 'draft'}
                  onClick={() => void onMaterialize(topic)}
                >
                  写入图谱
                </button>
                <button
                  type="button"
                  className="curriculum__btn curriculum__btn--ghost"
                  disabled={busy !== null || topic.status === 'draft'}
                  onClick={() => void onShowPath(topic)}
                >
                  看学习顺序
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {outline ? (
        <article className="curriculum__panel">
          <h2>
            {outline.title} · 共 {outline.nodes.length} 个知识点
            <small>（第 {outline.version} 版）</small>
          </h2>
          <ol className="curriculum__nodes">
            {outline.nodes.map((node) => (
              <li key={node.code}>
                <strong>{node.name}</strong>
                <span className="curriculum__difficulty">难度 {node.difficulty}</span>
                {node.summary ? <p>{node.summary}</p> : null}
                {node.prereqs.length > 0 ? (
                  <small>前置：{node.prereqs.join('、')}</small>
                ) : (
                  <small>起点，无前置</small>
                )}
              </li>
            ))}
          </ol>
        </article>
      ) : null}

      {path ? (
        <article className="curriculum__panel">
          <h2>从零开始的学习顺序（共 {path.total} 步）</h2>
          <ol className="curriculum__path">
            {path.nodes.map((node, index) => (
              <li key={node.code}>
                <span className="curriculum__step">{index + 1}</span>
                <strong>{node.name}</strong>
                <span className="curriculum__difficulty">第 {node.depth} 层</span>
              </li>
            ))}
          </ol>
        </article>
      ) : null}

      {active && !outline && !path ? (
        <p className="curriculum__hint">
          当前选中「{active.title}」。点「生成大纲」让 AI 拆解。
        </p>
      ) : null}
    </section>
  );
}

function statusLabel(status: CurriculumTopic['status']): string {
  switch (status) {
    case 'draft':
      return '待生成';
    case 'generating':
      return '生成中';
    case 'ready':
      return '已就绪';
    case 'failed':
      return '生成失败';
    default:
      return status;
  }
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return error instanceof Error ? error.message : '操作失败，请重试';
}
