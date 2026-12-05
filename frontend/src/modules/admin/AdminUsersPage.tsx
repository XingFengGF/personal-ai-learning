/**
 * 管理 · 用户激活页（``/admin/users``）。
 *
 * 后端契约（都是 ``identity/api.py`` 的 admin 路由，``require_platform_admin``）：
 *
 * | 功能     | 接口 |
 * | -------- | ---- |
 * | 用户列表 | `GET  /identity/admin/users?limit&offset`（按 created_at 升序，limit ≤ 200）|
 * | 激活     | `POST /identity/admin/users/{user_id}/activate` |
 *
 * 为什么这里需要激活：注册接口把账号建成 ``is_active=false``（见
 * ``identity/service.py::register``），登录会返回 403 ``account_inactive``，
 * 必须先由平台管理员激活。本页就是那个入口，**不需要** CLI。
 *
 * 只暴露「激活」不暴露「停用」：``/deactivate`` 会同时吊销该用户所有 refresh
 * token，误点代价高；确实要停用时走后端 CLI / admin 接口人工确认。
 */
import { useMemo, useState } from 'react';
import type { ReactElement } from 'react';

import { ApiError } from '../../kernel/api/client';
import type { User } from '../../kernel/api/types';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { activateUser, listAdminUsers } from './api';
import { AdminGate } from './AdminGate';
import { AdminSpaceGate } from './AdminSpaceGate';
import { platformRoleLabel, shortId } from './format';
import './admin.css';

/** 后端 ``limit`` 上限是 200；一次拉满，前端本地筛选三种状态。 */
const LIST_LIMIT = 200;

type StatusFilter = 'pending' | 'active' | 'all';

const STATUS_TABS: ReadonlyArray<{ value: StatusFilter; label: string }> = [
  { value: 'pending', label: '待激活' },
  { value: 'active', label: '已激活' },
  { value: 'all', label: '全部' },
];

function userDisplayName(user: User): string {
  const name = user.display_name?.trim();
  return name ? name : user.email;
}

function AdminUsersContent(): ReactElement {
  const { user: currentUser } = useAuth();
  const toast = useToast();

  const users = useAsyncData(() => listAdminUsers(LIST_LIMIT), []);
  const [status, setStatus] = useState<StatusFilter>('pending');
  const [pendingActivateId, setPendingActivateId] = useState<string | null>(null);
  const [activatingId, setActivatingId] = useState<string | null>(null);

  const allUsers = users.data ?? [];
  const pendingCount = useMemo(
    () => allUsers.filter((item) => !item.is_active).length,
    [allUsers],
  );
  const activeCount = allUsers.length - pendingCount;

  const visibleUsers = useMemo(() => {
    if (status === 'all') return allUsers;
    if (status === 'active') return allUsers.filter((item) => item.is_active);
    return allUsers.filter((item) => !item.is_active);
  }, [allUsers, status]);

  async function handleActivate(target: User): Promise<void> {
    setActivatingId(target.user_id);
    try {
      const updated = await activateUser(target.user_id);
      toast.success(
        `已激活 ${updated.email}。对方现在可以登录，首次登录会引导创建学习空间并选择学段。`,
      );
      setPendingActivateId(null);
      users.reload();
    } catch (error) {
      toast.error(
        error instanceof ApiError ? error.displayMessage : '激活失败，请稍后重试。',
      );
    } finally {
      setActivatingId(null);
    }
  }

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">用户激活</h1>
          <p className="page__subtitle">
            注册账号默认 <code>is_active=false</code>（登录返回 403{' '}
            <code>account_inactive</code>），需要平台管理员在这里激活。
            列表来自 <code>GET /identity/admin/users</code>，按注册时间升序，最多 {LIST_LIMIT} 条。
          </p>
        </div>
        <button
          type="button"
          className="btn btn--ghost"
          onClick={users.reload}
          disabled={users.loading}
        >
          刷新
        </button>
      </header>

      <div className="notice" role="status">
        <p>
          <strong>激活流程</strong>
        </p>
        <p className="muted">
          ① 用户注册 → ② 管理员在此点「激活」→ ③ 用户登录（第一次会看到「需要一个学习空间」，
          可在那里创建空间并选择学段，创建者自动成为 owner）。激活只改{' '}
          <code>users.is_active</code>，不会自动把用户加进任何空间。
        </p>
      </div>

      <div className="admin-tabs" role="tablist" aria-label="账号状态">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.value}
            type="button"
            role="tab"
            aria-selected={status === tab.value}
            className={`admin-tab${status === tab.value ? ' admin-tab--active' : ''}`}
            onClick={() => setStatus(tab.value)}
          >
            {tab.label}
            {tab.value === 'pending' && pendingCount > 0 ? `（${pendingCount}）` : null}
            {tab.value === 'active' && activeCount > 0 ? `（${activeCount}）` : null}
          </button>
        ))}
        <span className="admin-tabs__count muted">
          共 <strong>{allUsers.length}</strong> 个账号
          {users.loading ? ' · 加载中' : ''}
        </span>
      </div>

      {users.loading ? <LoadingBlock label="加载用户列表…" /> : null}

      {!users.loading && users.error ? (
        <ErrorState
          error={users.error}
          title={users.error.status === 403 ? '需要平台管理员' : '用户列表加载失败'}
          onRetry={users.reload}
          hint="GET /identity/admin/users 只允许 platform_role=admin 的账号，且需要登录态（不需要 space 上下文）。"
        />
      ) : null}

      {!users.loading && !users.error && allUsers.length === 0 ? (
        <EmptyState
          glyph="👥"
          title="还没有任何账号"
          description="用户在注册页创建账号后会出现在这里（默认待激活）。"
        />
      ) : null}

      {!users.loading && !users.error && allUsers.length > 0 && visibleUsers.length === 0 ? (
        <EmptyState
          glyph={status === 'pending' ? '✅' : '🙈'}
          title={status === 'pending' ? '没有待激活账号' : '该状态下没有账号'}
          description={
            status === 'pending'
              ? '所有账号都已激活。新用户注册后会出现在这个标签下。'
              : '切换上方的状态标签查看其他账号。'
          }
          action={
            status !== 'all' ? (
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={() => setStatus('all')}
              >
                查看全部
              </button>
            ) : null
          }
        />
      ) : null}

      {visibleUsers.length > 0 ? (
        <section className="card admin-section">
          <ul className="admin-members">
            {visibleUsers.map((item) => {
              const isSelf = currentUser?.user_id === item.user_id;
              const waiting = pendingActivateId === item.user_id;
              return (
                <li key={item.user_id} className="admin-member">
                  <div className="admin-member__main">
                    <strong>{userDisplayName(item)}</strong>
                    <span className="muted admin-member__sub">
                      {item.email} · id{' '}
                      <span className="mono" title={item.user_id}>
                        {shortId(item.user_id)}
                      </span>{' '}
                      · {platformRoleLabel(item.platform_role)}
                    </span>
                  </div>
                  <div className="admin-member__actions">
                    <span
                      className={`badge badge--${item.is_active ? 'emerald' : 'amber'} badge--sm`}
                    >
                      {item.is_active ? '已激活' : '待激活'}
                    </span>
                    {isSelf ? <span className="badge badge--outline badge--sm">我</span> : null}
                    {!item.is_active ? (
                      waiting ? (
                        <>
                          <button
                            type="button"
                            className="btn btn--primary btn--sm"
                            disabled={activatingId !== null}
                            onClick={() => void handleActivate(item)}
                          >
                            {activatingId === item.user_id ? '激活中…' : '确认激活'}
                          </button>
                          <button
                            type="button"
                            className="btn btn--ghost btn--sm"
                            disabled={activatingId !== null}
                            onClick={() => setPendingActivateId(null)}
                          >
                            取消
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          disabled={activatingId !== null}
                          onClick={() => setPendingActivateId(item.user_id)}
                        >
                          激活
                        </button>
                      )
                    ) : (
                      <span className="muted admin-member__locked">可正常登录</span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>

          {allUsers.length >= LIST_LIMIT ? (
            <p className="admin-list-foot muted">
              只显示最近 {LIST_LIMIT} 个账号（后端 limit 上限 200，按注册时间升序）。
              更早的待激活账号不在列表里，需要用后端 CLI / SQL 直接激活。
            </p>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

export default function AdminUsersPage(): ReactElement {
  return (
    <AdminGate>
      <AdminSpaceGate>
        <AdminUsersContent />
      </AdminSpaceGate>
    </AdminGate>
  );
}