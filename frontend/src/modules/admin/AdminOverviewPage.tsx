import { useState } from 'react';
import type { ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import {
  acceptConfirmation,
  listConfirmations,
  listContributions,
  rejectConfirmation,
} from './api';
import { AdminGate } from './AdminGate';
import { AdminSpaceGate } from './AdminSpaceGate';
import {
  confirmationKindLabel,
  describePayload,
  formatDateTime,
  platformRoleLabel,
  spaceRoleLabel,
} from './format';
import './admin.css';

/** 待确认项一次最多拉 50 条（后端上限 200，这里够用且省流量）。 */
const CONFIRMATION_FETCH_LIMIT = 50;
/** 概览页最多直接展示 20 条，其余引导去处理。 */
const CONFIRMATION_SHOW_LIMIT = 20;

const QUICK_LINKS: ReadonlyArray<{ to: string; title: string; description: string }> = [
  {
    to: '/admin/review',
    title: '贡献审核',
    description: '看待审核贡献，通过时可直接改字段，拒绝需填原因。',
  },
  {
    to: '/admin/spaces',
    title: '空间与成员',
    description: '新建空间、查看成员、邀请成员，或切换到其他空间。',
  },
  {
    to: '/questions',
    title: '题库',
    description: '审核通过后会发布成公共题，可在这里按学段检查结果。',
  },
  {
    to: '/settings',
    title: '个人设置',
    description: 'AI 网关与当前空间模型预设（owner/admin 可改）。',
  },
];

function AdminOverviewContent(): ReactElement {
  const { user, role, spaces, currentSpaceId, devMode } = useAuth();
  const toast = useToast();

  const pendingContributions = useAsyncData(
    () => listContributions('pending', 1),
    [currentSpaceId],
  );
  const confirmations = useAsyncData(
    () => listConfirmations('pending', CONFIRMATION_FETCH_LIMIT),
    [currentSpaceId],
  );

  const [busyId, setBusyId] = useState<string | null>(null);

  const currentSpace = spaces.find((item) => item.space.space_id === currentSpaceId)?.space ?? null;
  const platformRole = user?.platform_role ?? null;
  const pendingContributionCount = pendingContributions.data?.total ?? null;
  const pendingConfirmationCount = confirmations.data?.length ?? null;

  const refreshAll = (): void => {
    pendingContributions.reload();
    confirmations.reload();
  };

  async function resolveConfirmation(id: string, accepted: boolean): Promise<void> {
    setBusyId(id);
    try {
      if (accepted) await acceptConfirmation(id);
      else await rejectConfirmation(id);
      toast.success(accepted ? '已接受该待确认项。' : '已拒绝该待确认项。');
      confirmations.reload();
    } catch (error) {
      toast.error(
        error instanceof ApiError ? error.displayMessage : '处理待确认项失败，请稍后重试。',
      );
      // 409（已被处理）或 403：列表已过期，重新拉一次。
      if (error instanceof ApiError && (error.status === 403 || error.status === 409)) {
        confirmations.reload();
      }
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">管理</h1>
          <p className="page__subtitle">
            平台管理员控制台：贡献审核、空间与成员、待确认事项。所有数字都来自后端实时查询。
          </p>
        </div>
        <button
          type="button"
          className="btn btn--ghost"
          onClick={refreshAll}
          disabled={pendingContributions.loading || confirmations.loading}
        >
          刷新
        </button>
      </header>

      {/* 角色 ------------------------------------------------------------- */}
      <section className="card admin-section">
        <div className="card__header">
          <h2 className="card__title">① 当前身份</h2>
          <span className="badge badge--violet badge--sm">{platformRoleLabel(platformRole)}</span>
        </div>
        <dl className="admin-kv">
          <div>
            <dt>平台角色（user.platform_role）</dt>
            <dd>
              <code>{platformRole ?? '未知'}</code>
              <span className="badge badge--emerald badge--sm">
                {platformRole === 'admin' ? '可管理' : '只读'}
              </span>
            </dd>
          </div>
          <div>
            <dt>当前空间角色</dt>
            <dd>
              <code>{role ?? '未知'}</code> · {spaceRoleLabel(role)}
            </dd>
          </div>
          <div>
            <dt>当前空间</dt>
            <dd>
              {currentSpace ? (
                <>
                  {currentSpace.name}
                  <span className="muted">
                    {' '}
                    · {currentSpace.stage_tag} · {currentSpace.kind}
                  </span>
                </>
              ) : (
                <span className="muted">未选择</span>
              )}
            </dd>
          </div>
          <div>
            <dt>会话方式</dt>
            <dd>
              {devMode ? (
                <span className="badge badge--amber badge--sm">开发者会话（X-User-Id 头）</span>
              ) : (
                <span className="badge badge--outline badge--sm">Bearer 令牌</span>
              )}
            </dd>
          </div>
        </dl>
      </section>

      {/* 统计 ------------------------------------------------------------- */}
      <div className="admin-stats">
        <section className="card admin-stat">
          <div className="admin-stat__head">
            <span className="admin-stat__label">待审核贡献</span>
            <span className="badge badge--amber badge--sm">pending</span>
          </div>
          <p className="admin-stat__value">
            {pendingContributions.loading
              ? '…'
              : pendingContributions.error
                ? '—'
                : (pendingContributionCount ?? 0)}
          </p>
          {pendingContributions.error ? (
            <p className="admin-stat__hint">
              <code>{pendingContributions.error.code}</code>{' '}
              <button
                type="button"
                className="admin-linkbtn"
                onClick={pendingContributions.reload}
              >
                重试
              </button>
            </p>
          ) : (
            <p className="admin-stat__hint">来源 GET /questions/contributions?status=pending</p>
          )}
          <Link to="/admin/review" className="btn btn--primary btn--sm">
            去审核
          </Link>
        </section>

        <section className="card admin-stat">
          <div className="admin-stat__head">
            <span className="admin-stat__label">待确认事项</span>
            <span className="badge badge--sky badge--sm">pending</span>
          </div>
          <p className="admin-stat__value">
            {confirmations.loading
              ? '…'
              : confirmations.error
                ? '—'
                : (pendingConfirmationCount ?? 0)}
          </p>
          {confirmations.error ? (
            <p className="admin-stat__hint">
              <code>{confirmations.error.code}</code>{' '}
              <button type="button" className="admin-linkbtn" onClick={confirmations.reload}>
                重试
              </button>
            </p>
          ) : (
            <p className="admin-stat__hint">
              来源 GET /platform/confirmations?status=pending
              {pendingConfirmationCount === CONFIRMATION_FETCH_LIMIT
                ? `（≥${CONFIRMATION_FETCH_LIMIT}）`
                : ''}
            </p>
          )}
          <span className="muted admin-stat__inline">在下方列表里直接接受 / 拒绝</span>
        </section>
      </div>

      {/* 待确认 ----------------------------------------------------------- */}
      <section className="card admin-section">
        <div className="card__header">
          <h2 className="card__title">② 待确认事项</h2>
          <span className="muted">当前空间 · 仅显示 pending</span>
        </div>

        {confirmations.loading ? <LoadingBlock label="加载待确认事项…" /> : null}

        {!confirmations.loading && confirmations.error ? (
          <ErrorState
            error={confirmations.error}
            title="待确认事项加载失败"
            onRetry={confirmations.reload}
            hint="GET /platform/confirmations 需要 space 上下文；403 表示不是该空间成员。"
          />
        ) : null}

        {!confirmations.loading && !confirmations.error && pendingConfirmationCount === 0 ? (
          <EmptyState
            glyph="✅"
            title="没有待确认事项"
            description="所有待确认项都已处理完。有新的题目修正 / 计划调整时会出现在这里。"
            compact
          />
        ) : null}

        {!confirmations.loading && !confirmations.error && (pendingConfirmationCount ?? 0) > 0 ? (
          <ul className="admin-confirm-list">
            {(confirmations.data ?? []).slice(0, CONFIRMATION_SHOW_LIMIT).map((item) => (
              <li key={item.id} className="admin-confirm">
                <div className="admin-confirm__main">
                  <div className="row">
                    <span className="badge badge--violet badge--sm">
                      {confirmationKindLabel(item.kind)}
                    </span>
                    <span className="admin-confirm__time">{formatDateTime(item.created_at)}</span>
                  </div>
                  <p className="admin-confirm__payload" title={describePayload(item.payload, 2000)}>
                    {describePayload(item.payload)}
                  </p>
                  <p className="admin-confirm__meta">
                    dedupe_key <code>{item.dedupe_key}</code> · id <code>{item.id}</code>
                  </p>
                </div>
                <div className="admin-confirm__actions">
                  <button
                    type="button"
                    className="btn btn--primary btn--sm"
                    disabled={busyId !== null}
                    onClick={() => void resolveConfirmation(item.id, true)}
                  >
                    {busyId === item.id ? '处理中…' : '接受'}
                  </button>
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    disabled={busyId !== null}
                    onClick={() => void resolveConfirmation(item.id, false)}
                  >
                    拒绝
                  </button>
                </div>
              </li>
            ))}
          </ul>
        ) : null}

        {(pendingConfirmationCount ?? 0) > CONFIRMATION_SHOW_LIMIT ? (
          <p className="muted">
            仅展示前 {CONFIRMATION_SHOW_LIMIT} 条，共 {pendingConfirmationCount} 条。
          </p>
        ) : null}
      </section>

      {/* 快捷入口 --------------------------------------------------------- */}
      <section className="card admin-section">
        <div className="card__header">
          <h2 className="card__title">③ 快捷入口</h2>
        </div>
        <ul className="admin-quick">
          {QUICK_LINKS.map((link) => (
            <li key={link.to} className="admin-quick__item">
              <Link to={link.to} className="admin-quick__title">
                {link.title}
              </Link>
              <p className="admin-quick__desc">{link.description}</p>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export default function AdminOverviewPage(): ReactElement {
  return (
    <AdminGate>
      <AdminSpaceGate>
        <AdminOverviewContent />
      </AdminSpaceGate>
    </AdminGate>
  );
}