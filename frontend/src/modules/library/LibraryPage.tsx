import { useEffect, useState } from 'react';
import type { ChangeEvent, FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock, Spinner } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { createDocument, listDocuments, retryParseTask, submitParse } from './api';
import type { DocumentOut, ParseTaskOut } from './api';
import { errorMessage } from './errors';
import {
  documentStatusMeta,
  formatBytes,
  formatDateTime,
  readMetadataNumber,
  readResultSummary,
  readTaskErrorCode,
  shortId,
  taskStatusMeta,
} from './format';
import {
  MAX_UPLOAD_BYTES,
  defaultPasteName,
  isSupportedTextFile,
  readFileAsBase64,
  textToBase64,
} from './upload';
import { useParseTaskPolling } from './useParseTaskPolling';
import './library.css';

const DOCUMENT_LIMIT = 50;

type UploadMode = 'text' | 'file';

/**
 * ``/library``：文档列表 + 上传（粘贴文本优先 / 文件转 base64）
 * + 上传后自动发起解析 + 2 秒轮询（终态停止，失败可重试）。
 *
 * 后端没有删除接口，因此这里不提供删除；列表在「上传后 / 解析终态」自动重拉。
 */
export default function LibraryPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const toast = useToast();

  const [docLimit, setDocLimit] = useState(DOCUMENT_LIMIT);

  // 切换空间时回到第一页，避免沿用上一个空间的加载条数。
  useEffect(() => {
    setDocLimit(DOCUMENT_LIMIT);
  }, [currentSpaceId]);

  const documents = useAsyncData(
    () => listDocuments(docLimit, 0),
    [currentSpaceId, docLimit],
  );

  const [mode, setMode] = useState<UploadMode>('text');
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [fileBase64, setFileBase64] = useState<string | null>(null);
  const [fileReading, setFileReading] = useState(false);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [activeDocument, setActiveDocument] = useState<DocumentOut | null>(null);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);

  // 切换 space 后旧任务不再可见（后端按 space 隔离），面板与轮询一起清空。
  useEffect(() => {
    setActiveDocument(null);
    setActiveTaskId(null);
  }, [currentSpaceId]);

  const handleTerminal = (task: ParseTaskOut): void => {
    if (task.status === 'succeeded') {
      toast.success(`解析完成：第 ${task.parse_generation} 代 · 通道 ${task.channel}`);
    } else if (task.status === 'failed') {
      const code = readTaskErrorCode(task) ?? 'parse_failed';
      toast.error(`解析失败（${code}）：${task.last_error ?? '请查看任务详情'}`);
    } else if (task.status === 'cancelled') {
      toast.info('解析任务已取消');
    }
    // 文档 status 已由后端改成 parsed/failed，重拉列表让状态同步。
    documents.reload();
  };

  const polling = useParseTaskPolling(activeTaskId, { onTerminal: handleTerminal });

  /**
   * 提交解析并开始轮询。
   *
   * ``retryIfFailed``：同一 ``(document, generation)`` 已有失败任务时，``enqueue``
   * 会返回那条旧任务；文档行上的「重试解析」需要顺手调 retry，否则会立刻又看到失败。
   */
  const beginParse = async (
    document: DocumentOut,
    retryIfFailed: boolean,
  ): Promise<string> => {
    const submit = await submitParse(document.id, {
      parse_generation: document.parse_generation,
    });
    let taskId = submit.task_id;
    let status = submit.status;
    if (retryIfFailed && (submit.status === 'failed' || submit.status === 'cancelled')) {
      const retried = await retryParseTask(taskId);
      taskId = retried.id;
      status = retried.status;
    }
    setActiveDocument(document);
    setActiveTaskId(taskId);
    return status;
  };

  const handleUpload = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (uploading || fileReading) return;
    setFormError(null);

    let name: string;
    let mime: string;
    let contentBase64: string;

    if (mode === 'text') {
      if (!text.trim()) {
        setFormError('粘贴内容不能为空。');
        return;
      }
      name = title.trim() || defaultPasteName();
      mime = 'text/plain';
      contentBase64 = textToBase64(text);
    } else {
      if (!file) {
        setFormError('请选择一个文本文件。');
        return;
      }
      if (!fileBase64) {
        setFormError(fileReading ? '文件正在读取，请稍候…' : '文件内容尚未读取，请重新选择。');
        return;
      }
      if (file.size > MAX_UPLOAD_BYTES) {
        setFormError(
          `文件 ${file.name} 为 ${formatBytes(file.size)}，超过 2MB 上限；请改用粘贴文本，或先拆分文件。`,
        );
        return;
      }
      name = file.name;
      mime = file.type || 'text/plain';
      contentBase64 = fileBase64;
    }

    setUploading(true);
    try {
      const created = await createDocument({
        name: name.slice(0, 512),
        mime: mime.slice(0, 128),
        content_base64: contentBase64,
      });
      toast.success(created.reused ? '相同内容已存在，复用已有文档' : '文档已保存');
      documents.reload();

      // 上传成功即自动发起解析（POST /documents/{id}/parse）。
      const startedStatus = await beginParse(created, false);
      toast.info(
        startedStatus === 'succeeded'
          ? '该文档此前已解析完成，可直接检索'
          : '已发起解析，每 2 秒轮询进度',
      );

      if (mode === 'text') {
        setTitle('');
        setText('');
      } else {
        setFile(null);
        setFileBase64(null);
        setFileInputKey((current) => current + 1);
      }
    } catch (error) {
      toast.error(errorMessage(error, '上传失败'));
    } finally {
      setUploading(false);
    }
  };

  const handleRetryDocument = async (document: DocumentOut): Promise<void> => {
    setFormError(null);
    try {
      await beginParse(document, true);
      toast.info('已重新发起解析');
    } catch (error) {
      toast.error(errorMessage(error, '重新解析失败'));
    }
  };

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const input = event.currentTarget;
    const next = input.files?.[0] ?? null;
    setFileBase64(null);
    setFormError(null);

    if (!next) {
      setFile(null);
      return;
    }
    if (next.size > MAX_UPLOAD_BYTES) {
      setFile(null);
      input.value = '';
      setFormError(
        `文件 ${next.name} 为 ${formatBytes(next.size)}，超过 2MB 上限；请改用粘贴文本，或先拆分文件。`,
      );
      return;
    }
    if (!isSupportedTextFile(next)) {
      setFile(null);
      input.value = '';
      setFormError(
        `暂不支持 ${next.name}：本地解析通道仅接受文本类文件（txt / md / csv / json / yaml / tex / log）。`,
      );
      return;
    }

    setFile(next);
    setFileReading(true);
    try {
      const base64 = await readFileAsBase64(next);
      setFileBase64(base64);
    } catch (error) {
      setFile(null);
      setFormError(errorMessage(error, '读取文件失败'));
    } finally {
      setFileReading(false);
    }
  };

  const items = documents.data?.items ?? [];
  const total = documents.data?.total ?? documents.data?.count ?? items.length;

  const task = polling.task;
  const taskMeta = taskStatusMeta(task?.status ?? undefined);
  const summary = readResultSummary(task);
  const errorCode = readTaskErrorCode(task);
  const attemptsExhausted = task !== null && task.attempt_count >= task.max_attempts;
  const canSubmit =
    !uploading &&
    !fileReading &&
    (mode === 'text' ? text.trim().length > 0 : file !== null && fileBase64 !== null);

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">知识库</h1>
          <p className="page__subtitle">
            上传笔记或文本文件 → 自动解析切块 → 在这里查看状态，去检索页做混合检索。
          </p>
        </div>
        <Link to="/library/search" className="btn btn--primary">
          去检索
        </Link>
      </header>

      <div className="lib-layout">
        <section className="card lib-upload">
          <div className="card__header">
            <h2 className="card__title">上传文档</h2>
            <span className="muted">≤ 2MB</span>
          </div>

          <div className="lib-modes" role="tablist" aria-label="上传方式">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'text'}
              className={`lib-mode${mode === 'text' ? ' lib-mode--active' : ''}`}
              onClick={() => {
                setMode('text');
                setFormError(null);
              }}
            >
              粘贴文本
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'file'}
              className={`lib-mode${mode === 'file' ? ' lib-mode--active' : ''}`}
              onClick={() => {
                setMode('file');
                setFormError(null);
              }}
            >
              上传文件
            </button>
          </div>

          <form className="lib-form" onSubmit={(event) => void handleUpload(event)}>
            {mode === 'text' ? (
              <>
                <div className="field">
                  <label htmlFor="library-title">标题（可选）</label>
                  <input
                    id="library-title"
                    className="input"
                    placeholder="默认：粘贴文本-日期时间.md"
                    value={title}
                    maxLength={200}
                    disabled={uploading}
                    onChange={(event) => setTitle(event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="library-text">内容</label>
                  <textarea
                    id="library-text"
                    className="textarea lib-textarea"
                    placeholder="把笔记、讲义、错题整理粘贴到这里（按 UTF-8 编码上传为 text/plain）"
                    value={text}
                    disabled={uploading}
                    onChange={(event) => setText(event.target.value)}
                  />
                  <span className="field__hint">{text.length} 字 · 上传后自动发起解析</span>
                </div>
              </>
            ) : (
              <>
                <div className="field">
                  <label htmlFor="library-file">文本文件</label>
                  <input
                    key={fileInputKey}
                    id="library-file"
                    className="input lib-file"
                    type="file"
                    accept=".txt,.md,.markdown,.rst,.csv,.json,.yaml,.yml,.tex,.log,text/*"
                    disabled={uploading}
                    onChange={(event) => {
                      void handleFileChange(event);
                    }}
                  />
                  <span className="field__hint">
                    txt / md / csv / json / yaml / tex / log，≤ 2MB；读取后用 FileReader
                    转 base64 提交。PDF / Word 等二进制文件暂不支持。
                  </span>
                </div>
                {file ? (
                  <div className="lib-filemeta">
                    <span className="truncate" title={file.name}>
                      {file.name}
                    </span>
                    <span className="muted">{formatBytes(file.size)}</span>
                    <span className="badge badge--outline">
                      {fileReading ? '读取中…' : fileBase64 ? '已就绪' : '未读取'}
                    </span>
                  </div>
                ) : null}
              </>
            )}

            {formError ? (
              <div className="notice notice--danger" role="alert">
                {formError}
              </div>
            ) : null}

            <button type="submit" className="btn btn--primary btn--block" disabled={!canSubmit}>
              {uploading ? '上传中…' : '上传并开始解析'}
            </button>
            <p className="lib-form__hint">
              内容以 <code>content_base64</code> 提交（后端 sha256 去重：重复内容会复用已有文档）。
            </p>
          </form>
        </section>

        <section className="card card--flush lib-docs">
          <div className="lib-docs__head">
            <span>
              共 <strong>{total}</strong> 份文档（已显示 {items.length}）
              {documents.loading ? '（加载中…）' : ''}
            </span>
          </div>

          {documents.loading ? <LoadingBlock label="加载文档…" /> : null}

          {!documents.loading && documents.error ? (
            <div className="lib-docs__state">
              <ErrorState
                error={documents.error}
                title="文档列表加载失败"
                onRetry={documents.reload}
                hint="GET /ingestion/documents 需要 space 上下文；请确认已选择空间并登录。"
              />
            </div>
          ) : null}

          {!documents.loading && !documents.error && items.length === 0 ? (
            <EmptyState
              glyph="📚"
              title="知识库还没有文档"
              description="把笔记粘贴到左侧，或上传一个 txt / md 文件；上传后会自动解析并建立索引。"
            />
          ) : null}

          {items.length > 0 ? (
            <ul className="lib-doclist">
              {items.map((document) => {
                const meta = documentStatusMeta(document.status);
                const chunks = readMetadataNumber(document.metadata, 'chunk_count');
                const textChars = readMetadataNumber(document.metadata, 'text_chars');
                return (
                  <li key={document.id} className="lib-doc">
                    <div className="lib-doc__main">
                      <div className="row">
                        <span className="lib-doc__name" title={document.name}>
                          {document.name}
                        </span>
                        <span className={`badge badge--${meta.tone}`}>{meta.label}</span>
                        <span className="badge badge--outline">第 {document.parse_generation} 代</span>
                        {chunks !== null ? (
                          <span className="badge badge--slate">{chunks} 块</span>
                        ) : null}
                        {textChars !== null ? (
                          <span className="badge badge--slate">{textChars} 字</span>
                        ) : null}
                      </div>
                      <p className="lib-doc__meta">
                        {formatBytes(document.size_bytes)} · {document.mime} · 上传{' '}
                        {formatDateTime(document.created_at)} · 更新{' '}
                        {formatDateTime(document.updated_at)}
                      </p>
                      <p className="lib-doc__meta mono">
                        id {shortId(document.id)} · sha256 {shortId(document.sha256)} · 索引 v
                        {document.index_version}
                      </p>
                    </div>
                    <div className="lib-doc__actions">
                      {document.status === 'failed' ? (
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          onClick={() => {
                            void handleRetryDocument(document);
                          }}
                        >
                          重试解析
                        </button>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : null}

          {!documents.loading && !documents.error && items.length < total ? (
            <div className="lib-docs__more">
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                disabled={docLimit >= 200}
                onClick={() => setDocLimit((current) => Math.min(current + DOCUMENT_LIMIT, 200))}
              >
                {docLimit >= 200 ? '已加载到上限（200）' : '加载更多'}
              </button>
            </div>
          ) : null}
        </section>
      </div>

      {activeTaskId ? (
        <section className="card lib-task">
          <div className="card__header">
            <h2 className="card__title">
              解析进度
              {activeDocument ? (
                <span className="lib-task__doc">· {activeDocument.name}</span>
              ) : null}
            </h2>
            <span className={`badge badge--${taskMeta.tone}`}>{taskMeta.label}</span>
          </div>

          <dl className="lib-facts">
            <div>
              <dt>任务 ID</dt>
              <dd className="mono">{shortId(task?.id ?? activeTaskId)}</dd>
            </div>
            <div>
              <dt>解析通道</dt>
              <dd>{task?.channel ?? '—'}</dd>
            </div>
            <div>
              <dt>解析代数</dt>
              <dd>{task ? `第 ${task.parse_generation} 代` : '—'}</dd>
            </div>
            <div>
              <dt>尝试次数</dt>
              <dd>{task ? `${task.attempt_count} / ${task.max_attempts}` : '—'}</dd>
            </div>
            <div>
              <dt>成本</dt>
              <dd>{task ? `${task.cost_credits.toFixed(4)} credits` : '—'}</dd>
            </div>
            <div>
              <dt>置信度</dt>
              <dd>{task?.parser_confidence !== null && task?.parser_confidence !== undefined ? task.parser_confidence.toFixed(3) : '—'}</dd>
            </div>
          </dl>

          {polling.polling ? (
            <p className="lib-poll">
              <Spinner label="轮询解析进度" />
              <span>每 2 秒轮询一次，到达终态自动停止。</span>
            </p>
          ) : null}

          {polling.pollError ? (
            <ErrorState
              error={polling.pollError}
              title="解析进度轮询失败"
              onRetry={polling.resume}
              hint="任务可能仍在后端运行；「恢复轮询」只重新拉状态，不会重复提交解析。"
            />
          ) : null}

          {task?.status === 'failed' ? (
            <div className="notice notice--danger lib-failure">
              <strong>解析失败（{errorCode ?? 'parse_failed'}）</strong>
              <span>{task.last_error ?? '后端未返回 last_error'}</span>
              <span className="muted">
                尝试 {task.attempt_count} / {task.max_attempts}
                {attemptsExhausted ? ' · 已达上限，需重新上传或调整解析配置' : ' · 可以重试'}
              </span>
              <div className="lib-failure__actions">
                <button
                  type="button"
                  className="btn btn--danger btn--sm"
                  disabled={polling.retrying || attemptsExhausted}
                  onClick={() => {
                    void polling.retry();
                  }}
                >
                  {polling.retrying ? '重试中…' : attemptsExhausted ? '已达最大尝试次数' : '重试解析'}
                </button>
              </div>
            </div>
          ) : null}

          {task?.status === 'succeeded' ? (
            <div className="notice notice--success lib-success">
              <strong>解析完成，已建立索引</strong>
              <ul className="lib-summary">
                <li>
                  切块 <strong>{summary?.chunk_count ?? '—'}</strong>
                </li>
                <li>
                  页数 <strong>{summary?.page_count ?? '—'}</strong>
                </li>
                <li>
                  索引版本 <strong>v{summary?.index_version ?? '—'}</strong>
                </li>
                <li>
                  通道 <strong>{summary?.channel_used ?? task.channel}</strong>
                </li>
                <li>
                  PII 脱敏{' '}
                  <strong>
                    {summary?.pii_scrubbed === null || summary?.pii_scrubbed === undefined
                      ? '—'
                      : summary.pii_scrubbed
                        ? '是'
                        : '否'}
                  </strong>
                </li>
              </ul>
              <div className="lib-success__actions">
                <Link to="/library/search" className="btn btn--primary btn--sm">
                  去检索
                </Link>
                <span className="muted">检索接口：POST /ingestion/retrieval/search</span>
              </div>
            </div>
          ) : null}

          {task?.status === 'cancelled' ? (
            <div className="notice notice--warn">任务已被取消，可重新提交解析。</div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}