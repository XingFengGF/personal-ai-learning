import { useState } from 'react';
import type { ReactElement } from 'react';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { getGrowthOverview, getGrowthReport, listGrowthSnapshots } from './api';
import type { GrowthPeriod, GrowthSectionKey } from './api';
import {
  asItemArray,
  countOf,
  formatMoment,
  formatScalar,
  isBackendDisabled,
  isRecord,
  normalizeSection,
  PERIOD_OPTIONS,
  percentOf,
} from './labels';
import type { SectionShape } from './labels';
import './report.css';

/** 报告六个分区：标题、口径说明与渲染顺序。 */
const SECTION_DEFS: ReadonlyArray<{
  key: GrowthSectionKey;
  title: string;
  subtitle: string;
  glyph: string;
}> = [
  {
    key: 'evidence',
    title: '证据',
    subtitle: '本期新增的作答证据条数与独立样本。',
    glyph: '🧾',
  },
  {
    key: 'mastery',
    title: '掌握度',
    subtitle: '知识点的掌握概率、覆盖与复习状态。',
    glyph: '📈',
  },
  {
    key: 'tasks',
    title: '任务',
    subtitle: '调度器本期分配的任务与完成情况。',
    glyph: '🗂️',
  },
  {
    key: 'weak_points',
    title: '薄弱点',
    subtitle: '正确率偏低、应优先补救的知识点。',
    glyph: '🎯',
  },
  {
    key: 'top_gains',
    title: '最大提升',
    subtitle: '本期提升幅度最大的知识点。',
    glyph: '🚀',
  },
  {
    key: 'suggestions',
    title: '下一步建议',
    subtitle: '基于本期数据给出的行动项。',
    glyph: '💡',
  },
];

/**
 * 学习报告页：``/report``。
 *
 * 数据源（见 api.ts）：
 * - ``GET /platform/growth/overview?period=`` —— 概览数字；
 * - ``GET /platform/growth/report?period=`` —— 六分区明细；
 * - ``GET /platform/growth/snapshots?limit=12`` —— 历史快照。
 *
 * 三件套：请求中 → LoadingBlock；404/403 → ErrorState + 「后端未启用」提示；
 * 空数据 → 统一画「0」。任一接口失败都不影响其余卡片，页面不会白屏。
 */
export default function ReportPage(): ReactElement {
  const { currentSpaceId } = useAuth();
  const [period, setPeriod] = useState<GrowthPeriod>('week');

  // 周期变化 → overview / report 重取；snapshots 与周期无关，只随 space 重取。
  const overview = useAsyncData(() => getGrowthOverview(period), [currentSpaceId, period]);
  const report = useAsyncData(() => getGrowthReport(period), [currentSpaceId, period]);
  const snapshots = useAsyncData(() => listGrowthSnapshots(12), [currentSpaceId]);

  // 概览挂了也能从 report 回退出数字；两处都缺 → 0。
  const source = overview.data ?? report.data ?? null;
  const evidenceCount = countOf(source?.evidence);
  const masteryPercent = percentOf(source?.mastery);
  const taskCount = countOf(source?.tasks);
  const weakCount = countOf(source?.weak_points);

  const overviewDisabled = isBackendDisabled(overview.error);
  const reportDisabled = isBackendDisabled(report.error);
  const snapshotsDisabled = isBackendDisabled(snapshots.error);
  const anyDisabled = overviewDisabled || reportDisabled || snapshotsDisabled;

  const snapshotList = asItemArray(snapshots.data).slice(0, 12);
  const periodLabel =
    PERIOD_OPTIONS.find((option) => option.value === period)?.label ?? period;

  const reloadAll = (): void => {
    overview.reload();
    report.reload();
    snapshots.reload();
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">学习报告</h1>
          <p className="page__subtitle">
            {periodLabel}的成长报告 · 数据来自 <code>/platform/growth</code>
            ，前端只做聚合展示，指标口径由后端决定。
          </p>
        </div>
        <div className="row">
          <div className="report-periods" role="group" aria-label="报告周期">
            {PERIOD_OPTIONS.map((option) => (
              <button
                key={option.value}
                type="button"
                className={`report-period${period === option.value ? ' report-period--active' : ''}`}
                aria-pressed={period === option.value}
                title={option.hint}
                onClick={() => setPeriod(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>
          <button type="button" className="btn btn--ghost" onClick={reloadAll}>
            刷新
          </button>
        </div>
      </header>

      {anyDisabled ? (
        <div className="notice notice--warn" role="status">
          <strong>后端未启用：/platform/growth 接口暂不可用</strong>
          <span>
            overview / report / snapshots 至少一个返回 404 或 403（后端模块未挂载，或当前账号没有
            platform 权限）。本页按 0 展示且不会白屏，接口上线后刷新即可看到数据。
          </span>
        </div>
      ) : null}

      <section className="report-stats" aria-label="本期概览">
        <StatCard
          label="证据条数"
          value={String(evidenceCount)}
          hint="本周期新增的作答证据"
          loading={overview.loading || report.loading}
        />
        <StatCard
          label="掌握度"
          value={`${Math.round(masteryPercent)}%`}
          hint="纳入统计知识点的平均掌握概率"
          loading={overview.loading || report.loading}
        />
        <StatCard
          label="任务数"
          value={String(taskCount)}
          hint="调度器本周期分配的任务"
          loading={overview.loading || report.loading}
        />
        <StatCard
          label="薄弱点"
          value={String(weakCount)}
          hint="建议优先复习的知识点"
          loading={overview.loading || report.loading}
        />
      </section>

      {!overview.loading && overview.error && !overviewDisabled ? (
        <p className="report-inline-warn">
          概览接口暂不可用（{overview.error.message}），数字已回退到报告接口。
        </p>
      ) : null}

      {report.loading ? (
        <section className="card">
          <LoadingBlock label="正在生成学习报告…" />
        </section>
      ) : null}

      {!report.loading && report.error ? (
        <ErrorState
          error={report.error}
          title="学习报告加载失败"
          onRetry={report.reload}
          hint={
            reportDisabled
              ? '后端未启用：/platform/growth/report 返回 404/403。下方分区按 0 展示，接口挂载后会自动出现数据。'
              : '可稍后重试；下方六个分区与概览数字不会因此白屏。'
          }
        />
      ) : null}

      <div className="grid-2">
        {SECTION_DEFS.map((section) => (
          <section className="card report-card" key={section.key}>
            <div className="card__header">
              <h2 className="card__title">
                <span className="report-card__glyph" aria-hidden="true">
                  {section.glyph}
                </span>
                {section.title}
              </h2>
            </div>
            <p className="card__subtitle">{section.subtitle}</p>
            {report.loading ? (
              <p className="report-pending">正在汇总…</p>
            ) : (
              <SectionBody section={report.data?.[section.key]} />
            )}
          </section>
        ))}
      </div>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">历史快照</h2>
          {!snapshots.loading && !snapshots.error ? (
            <span className="muted">最近 {snapshotList.length} 条 · 上限 12</span>
          ) : null}
        </div>
        <p className="card__subtitle">
          每次快照是当时的指标切片（<code>/platform/growth/snapshots?limit=12</code>），用于对比周期间变化。
        </p>

        {snapshots.loading ? <LoadingBlock label="加载历史快照…" /> : null}
        {!snapshots.loading && snapshots.error ? (
          <ErrorState
            error={snapshots.error}
            title="历史快照加载失败"
            onRetry={snapshots.reload}
            hint={
              snapshotsDisabled
                ? '后端未启用：/platform/growth/snapshots 返回 404/403，接口挂载后会自动出现。'
                : '可稍后重试；不影响上方报告内容。'
            }
          />
        ) : null}
        {!snapshots.loading && !snapshots.error ? (
          snapshotList.length === 0 ? (
            <SectionBody section={snapshotList} />
          ) : (
            <ul className="report-list">
              {snapshotList.map((item, index) => (
                <SnapshotRow key={`snapshot-${index}`} item={item} index={index} />
              ))}
            </ul>
          )
        ) : null}
      </section>

      <section className="card report-tip">
        <h2 className="card__title">口径说明</h2>
        <p className="card__subtitle">
          报告由后端按周期聚合：证据只统计独立作答（E1/E4/E5），掌握度是 Beta 后验的读时派生值而非考试分数；
          前端不重算任何指标，接口字段缺失时一律按 0 展示。404/403 通常意味着{' '}
          <code>/platform/growth</code> 尚未挂载，不是前端故障。
        </p>
      </section>
    </div>
  );
}

function StatCard({
  label,
  value,
  hint,
  loading,
}: {
  label: string;
  value: string;
  hint: string;
  loading: boolean;
}): ReactElement {
  return (
    <div className="card report-stat">
      <span className="stat__label">{label}</span>
      <span className="stat__value">{loading ? '…' : value}</span>
      <span className="report-stat__hint">{hint}</span>
    </div>
  );
}

/** 分区正文：空 → 0；标量 → 大数字；对象 → 键值表；数组 → 列表。 */
function SectionBody({ section }: { section: unknown }): ReactElement {
  const shape: SectionShape = normalizeSection(section);

  if (shape.kind === 'empty') {
    return (
      <div className="report-zero">
        <span className="report-zero__value">0</span>
        <span className="report-zero__hint">该周期暂无数据</span>
      </div>
    );
  }

  if (shape.kind === 'scalar') {
    return (
      <div className="report-metric">
        <span className="report-metric__value">{shape.value}</span>
        <span className="report-metric__label">{shape.label}</span>
      </div>
    );
  }

  if (shape.kind === 'entries') {
    return (
      <dl className="report-entries">
        {shape.entries.map((entry) => (
          <div className="report-entry" key={entry.key}>
            <dt>{entry.label}</dt>
            <dd>{entry.value}</dd>
          </div>
        ))}
      </dl>
    );
  }

  return (
    <ul className="report-list">
      {shape.items.map((item) => (
        <li className="report-item" key={item.key}>
          <div className="row">
            <span className="report-item__title">{item.title}</span>
            {item.tags.map((tag) => (
              <span className={`badge badge--sm badge--${tag.tone}`} key={tag.key}>
                {tag.label}
              </span>
            ))}
          </div>
          {item.detail ? <p className="report-item__meta">{item.detail}</p> : null}
        </li>
      ))}
    </ul>
  );
}

/** 快照行：时间做标题，指标做摘要。 */
function SnapshotRow({ item, index }: { item: unknown; index: number }): ReactElement {
  if (!isRecord(item)) {
    return (
      <li className="report-item">
        <span className="report-item__title">{formatScalar(item)}</span>
      </li>
    );
  }

  const moment =
    item['captured_at'] ?? item['created_at'] ?? item['snapshot_date'] ?? item['date'] ?? item['period'];
  const title = moment ? formatMoment(moment) : `快照 ${index + 1}`;
  const metrics = item['metrics'] ?? item['payload'] ?? item;
  const shape = normalizeSection(metrics);

  const summary =
    shape.kind === 'entries'
      ? shape.entries
          .slice(0, 4)
          .map((entry) => `${entry.label} ${entry.value}`)
          .join(' · ')
      : shape.kind === 'list'
        ? `${shape.items.length} 项指标`
        : shape.kind === 'scalar'
          ? `${shape.label} ${shape.value}`
          : '无指标';

  const periodValue = item['period'];

  return (
    <li className="report-item">
      <div className="row">
        <span className="report-item__title">{title}</span>
        {typeof periodValue === 'string' && periodValue ? (
          <span className="badge badge--sm badge--outline">{periodValue}</span>
        ) : null}
      </div>
      <p className="report-item__meta">{summary}</p>
    </li>
  );
}