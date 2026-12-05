/**
 * settings 模块 · 「空间策略」区块（可折叠）。
 *
 * 一个卡片里管 5 个 platform 配置段，每段独立保存（后端 `PUT /config/{section}`
 * 是"补丁 + 热更 + 记版本"的语义）：
 *
 * | 段 | 可编辑项 | 只读项 |
 * | -- | -------- | ------ |
 * | `tutor`          | max_hint_level / policy / solution_view | l0_l4_thresholds 等其余键 |
 * | `aqse`           | difficulty_range[0..1] / cooldown_days | weights / task_profiles |
 * | `capacity`       | daily_new_max / daily_review_max / daily_other_max / daily_minutes | — |
 * | `parse_routing`  | —（只读 JSON 折叠） | 全部 |
 * | `external_egress`| deny_by_default | allow_list 全部 |
 *
 * 权限：`GET /config/{section}` 任一 space 成员可读（只读渲染），`PUT` / `versions`
 * / `rollback` 仅 owner/admin —— 非管理员看到只读表单 + 「需要管理员」提示，保存与
 * 回滚按钮不可用，也不会去拉版本历史（避免必 403 的请求）。
 */
import { useEffect, useMemo, useState } from 'react';
import type { ReactElement } from 'react';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { useToast } from '../../kernel/ui/Toast';
import { AqseForm, CapacityForm, EgressForm, TutorForm } from './PolicyForms';
import {
  EXTERNAL_SECTION,
  POLICY_SECTIONS,
  getConfigSection,
  listConfigVersions,
  putConfigSection,
  readConfigIssues,
  rollbackConfig,
} from './policyApi';
import type { ConfigIssue, ConfigVersionRow, PolicySection } from './policyApi';
import { formatDateTime, prettyJson } from './policyValues';

type SectionValues = Record<PolicySection, Record<string, unknown>>;

const SECTION_LABELS: Record<PolicySection, string> = {
  tutor: '导师策略 tutor',
  aqse: '出题难度 aqse',
  capacity: '每日容量 capacity',
  parse_routing: '解析路由 parse_routing',
  external_egress: '外部出网 external_egress',
};

/** 5 个段并发读；任一段失败即整块进错误态（比只渲染一半更难误判）。 */
async function loadSections(): Promise<SectionValues> {
  const pairs = await Promise.all(
    POLICY_SECTIONS.map(async (section) => {
      const response = await getConfigSection(section);
      return [section, response.value ?? {}] as const;
    }),
  );
  return Object.fromEntries(pairs) as SectionValues;
}

function asMessage(error: unknown): string {
  if (error instanceof ApiError) return error.displayMessage;
  if (error instanceof Error) return error.message;
  return '操作失败，请稍后重试。';
}

export function SpacePolicySection(): ReactElement {
  const { role } = useAuth();
  const toast = useToast();
  const isAdmin = role === 'owner' || role === 'admin';

  const [expanded, setExpanded] = useState(true);
  const sections = useAsyncData(loadSections, []);
  const versions = useAsyncData(() => listConfigVersions(20, 0), [], { enabled: isAdmin });

  // 保存成功后把服务端回传的「生效值」盖在 GET 结果上，免二次拉取即可重播种草稿。
  const [patched, setPatched] = useState<Partial<SectionValues>>({});
  const [savingSection, setSavingSection] = useState<PolicySection | null>(null);
  const [issues, setIssues] = useState<Partial<Record<PolicySection, ConfigIssue[]>>>({});
  const [errors, setErrors] = useState<Partial<Record<PolicySection, string>>>({});
  const [pendingRollback, setPendingRollback] = useState<ConfigVersionRow | null>(null);
  const [rollingBack, setRollingBack] = useState(false);
  const [rollbackError, setRollbackError] = useState<string | null>(null);

  const values = useMemo<SectionValues | null>(() => {
    if (!sections.data) return null;
    return { ...sections.data, ...patched } as SectionValues;
  }, [sections.data, patched]);

  // 重新拉到新数据时丢掉上一轮的「已保存覆盖」与报错，避免旧值盖住新结果。
  useEffect(() => {
    setPatched({});
    setIssues({});
    setErrors({});
    setPendingRollback(null);
    setRollbackError(null);
  }, [sections.data]);

  async function handleSave(section: PolicySection, patch: Record<string, unknown>): Promise<void> {
    if (Object.keys(patch).length === 0) return;
    setSavingSection(section);
    setIssues((previous) => ({ ...previous, [section]: [] }));
    setErrors((previous) => ({ ...previous, [section]: undefined }));

    try {
      const result = await putConfigSection(section, patch);
      setPatched((previous) => ({ ...previous, [section]: result.value }));
      toast.success(
        `「${SECTION_LABELS[section]}」已保存并热生效（registry v${result.registry_version}）。`,
      );
      versions.reload();
    } catch (error) {
      if (error instanceof ApiError) {
        const parsed = readConfigIssues(error);
        setIssues((previous) => ({ ...previous, [section]: parsed }));
        setErrors((previous) => ({
          ...previous,
          [section]:
            error.status === 403
              ? '需要 space 管理员（owner/admin）权限才能发布配置；当前角色只读。'
              : error.displayMessage,
        }));
        toast.error(
          error.code === 'config_schema_invalid'
            ? '配置校验未通过（422 config_schema_invalid），请按字段提示修改。'
            : error.displayMessage,
        );
      } else {
        const message = asMessage(error);
        setErrors((previous) => ({ ...previous, [section]: message }));
        toast.error(message);
      }
    } finally {
      setSavingSection(null);
    }
  }

  async function handleRollback(row: ConfigVersionRow): Promise<void> {
    setRollingBack(true);
    setRollbackError(null);
    try {
      const result = await rollbackConfig(row.version);
      toast.success(
        `已回滚到版本 ${result.rolled_back_to}（section ${row.section}，registry v${result.registry_version}）。`,
      );
      setPendingRollback(null);
      // 全段重拉：回滚是按版本行的 section 生效，前端不必猜是哪一段。
      setPatched({});
      sections.reload();
      versions.reload();
    } catch (error) {
      const message = asMessage(error);
      setRollbackError(message);
      toast.error(message);
    } finally {
      setRollingBack(false);
    }
  }

  return (
    <section className="card settings-card settings-policy">
      <div className="card__header">
        <div>
          <h2 className="card__title">空间策略</h2>
          <p className="muted settings-policy__lead">
            当前 space 生效的 tutor / aqse / capacity / parse_routing / external_egress 五个配置段。
            保存即热更（不用重启后端），每次发布都会留一条版本快照，可在下方回滚。
          </p>
        </div>
        <div className="row">
          <span
            className={
              isAdmin ? 'badge badge--emerald badge--sm' : 'badge badge--outline badge--sm'
            }
          >
            {isAdmin ? '可编辑（owner/admin）' : '只读'}
          </span>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            aria-expanded={expanded}
            onClick={() => setExpanded((current) => !current)}
          >
            {expanded ? '收起' : '展开'}
          </button>
        </div>
      </div>

      {!expanded ? (
        <p className="muted">
          已收起。展开后可查看并（管理员）修改 5 个配置段与版本历史。
        </p>
      ) : null}

      {expanded ? (
        <>
          {!isAdmin ? (
            <div className="notice notice--warn" role="status">
              <p>
                <strong>只读：需要空间管理员</strong>
              </p>
              <p className="muted">
                只有 space 的 owner/admin 可以发布空间策略（后端 <code>PUT /platform/config/…</code>{' '}
                与版本接口都要求管理员）。当前角色为 <code>{role ?? '未知'}</code>
                ，下面展示的是当前生效值，可查看但不能保存/回滚。
              </p>
            </div>
          ) : null}

          {sections.loading ? <LoadingBlock label="读取空间策略（5 个配置段）…" /> : null}

          {!sections.loading && sections.error ? (
            <ErrorState
              error={sections.error}
              title={sections.error.status === 403 ? '需要 space 成员身份' : '空间策略读取失败'}
              onRetry={sections.reload}
              hint="读取走 GET /api/v1/platform/config/{section}；确认后端已启动、已选择 space 且 space 上下文有效。"
            />
          ) : null}

          {values ? (
            <div className="settings-policy__body">
              <TutorForm
                value={values.tutor}
                editable={isAdmin}
                saving={savingSection === 'tutor'}
                issues={issues.tutor ?? []}
                error={errors.tutor ?? null}
                onSave={(patch) => {
                  void handleSave('tutor', patch);
                }}
              />

              <AqseForm
                value={values.aqse}
                editable={isAdmin}
                saving={savingSection === 'aqse'}
                issues={issues.aqse ?? []}
                error={errors.aqse ?? null}
                onSave={(patch) => {
                  void handleSave('aqse', patch);
                }}
              />

              <CapacityForm
                value={values.capacity}
                editable={isAdmin}
                saving={savingSection === 'capacity'}
                issues={issues.capacity ?? []}
                error={errors.capacity ?? null}
                onSave={(patch) => {
                  void handleSave('capacity', patch);
                }}
              />

              <div className="settings-policy__block">
                <div className="settings-policy__block-head">
                  <h3 className="settings-policy__title">
                    解析路由 <code>parse_routing</code>
                  </h3>
                  <span className="badge badge--outline badge--sm">只读</span>
                </div>
                <p className="muted">
                  按阶段（k12 / exam_scan / college）与页型决定文档解析走哪个 agent、置信度下限与
                  页数上限。本页只读展示，不提供编辑入口。
                </p>
                <details className="settings-policy__json">
                  <summary>展开 parse_routing JSON（{Object.keys(values.parse_routing).length} 个顶层键）</summary>
                  <pre className="settings-code">{prettyJson(values.parse_routing)}</pre>
                </details>
              </div>

              <EgressForm
                value={values.external_egress}
                editable={isAdmin}
                saving={savingSection === 'external_egress'}
                issues={issues.external_egress ?? []}
                error={errors.external_egress ?? null}
                onSave={(patch) => {
                  void handleSave('external_egress', patch);
                }}
              />

              {/* 版本历史 + 回滚 ------------------------------------------- */}
              <div className="settings-policy__block">
                <div className="settings-policy__block-head">
                  <h3 className="settings-policy__title">版本历史与回滚</h3>
                  <div className="row">
                    <span className="muted">GET /platform/config/versions</span>
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      disabled={!isAdmin || versions.loading}
                      onClick={versions.reload}
                    >
                      刷新
                    </button>
                  </div>
                </div>

                {!isAdmin ? (
                  <p className="muted">需要 space 管理员（owner/admin）权限才能查看版本历史与执行回滚。</p>
                ) : null}

                {isAdmin && versions.loading ? <LoadingBlock label="读取配置版本…" /> : null}

                {isAdmin && !versions.loading && versions.error ? (
                  <p className="muted">
                    版本历史读取失败：{versions.error.displayMessage}
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      onClick={versions.reload}
                    >
                      重试
                    </button>
                  </p>
                ) : null}

                {isAdmin && !versions.loading && !versions.error && versions.data?.length === 0 ? (
                  <p className="muted">还没有配置版本记录。保存任意一段后这里会出现版本号。</p>
                ) : null}

                {isAdmin && versions.data && versions.data.length > 0 ? (
                  <ul className="settings-policy__versions">
                    {versions.data.map((row) => {
                      const external = row.section === EXTERNAL_SECTION;
                      const current = pendingRollback?.version === row.version;
                      return (
                        <li className="settings-version" key={row.version}>
                          <div className="settings-version__head">
                            <span className="badge badge--slate badge--sm">v{row.version}</span>
                            <code>{row.section}</code>
                            <span className="badge badge--outline badge--sm">
                              {row.scope ?? 'space'}
                            </span>
                            {(POLICY_SECTIONS as readonly string[]).includes(row.section) ? null : (
                              <span className="badge badge--amber badge--sm">非本页配置段</span>
                            )}
                            <span className="muted">{formatDateTime(row.created_at)}</span>
                            {row.change_note ? (
                              <span className="muted">· {row.change_note}</span>
                            ) : null}
                            <button
                              type="button"
                              className="btn btn--ghost btn--sm"
                              disabled={rollingBack || external}
                              title={
                                external
                                  ? '整树快照（section=*）不能作为回滚目标'
                                  : `回滚到版本 ${row.version}`
                              }
                              onClick={() => {
                                setRollbackError(null);
                                setPendingRollback(current ? null : row);
                              }}
                            >
                              {external ? '不可回滚' : current ? '取消' : '回滚'}
                            </button>
                          </div>
                          <details className="settings-version__detail">
                            <summary>查看变更内容（before / after）</summary>
                            <pre className="settings-code">
                              {prettyJson({ before: row.before, after: row.after })}
                            </pre>
                          </details>
                        </li>
                      );
                    })}
                  </ul>
                ) : null}

                {pendingRollback ? (
                  <div className="notice notice--warn" role="status">
                    <p>
                      <strong>确认回滚到版本 {pendingRollback.version}？</strong>
                    </p>
                    <p className="muted">
                      section <code>{pendingRollback.section}</code> · 记录于{' '}
                      {formatDateTime(pendingRollback.created_at)}。回滚会把该版本的{' '}
                      <code>after</code> 值重新发布到当前空间，并新增一条版本记录（历史不删除）。
                    </p>
                    <div className="row">
                      <button
                        type="button"
                        className="btn btn--primary btn--sm"
                        disabled={rollingBack}
                        onClick={() => {
                          void handleRollback(pendingRollback);
                        }}
                      >
                        {rollingBack ? '回滚中…' : '确认回滚'}
                      </button>
                      <button
                        type="button"
                        className="btn btn--ghost btn--sm"
                        disabled={rollingBack}
                        onClick={() => setPendingRollback(null)}
                      >
                        取消
                      </button>
                    </div>
                  </div>
                ) : null}

                {rollbackError ? (
                  <p className="field__error" role="alert">
                    {rollbackError}
                  </p>
                ) : null}
              </div>
            </div>
          ) : null}
        </>
      ) : null}
    </section>
  );
}