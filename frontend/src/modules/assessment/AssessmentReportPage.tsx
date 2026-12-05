import type { ReactElement } from 'react';
import { Link, useParams } from 'react-router-dom';

import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { knowledgeLabel, useKnowledgeNames } from '../../kernel/hooks/useKnowledgeNames';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { MasteryBadge } from '../../kernel/ui/MasteryBadge';
import {
  getAssessment,
  getAssessmentReport,
  hasErrorCode,
} from './api';
import type { CapabilityRadarPoint, KnowledgeChange } from './api';
import {
  deltaText,
  formatMoment,
  kindMeta,
  ratioText,
  scorePercent,
  scoreText,
  statusMeta,
} from './format';
import './assessment.css';

/** 报告页：``/assessment/:assessmentId/report``。 */
export default function AssessmentReportPage(): ReactElement {
  const { assessmentId = '' } = useParams<{ assessmentId: string }>();
  const { currentSpaceId } = useAuth();

  const report = useAsyncData(
    () => (assessmentId ? getAssessmentReport(assessmentId) : Promise.reject(new Error('缺少测评 id'))),
    [assessmentId, currentSpaceId],
    { enabled: Boolean(assessmentId) },
  );
  // 标题/题数等元信息在详情里；失败不影响报告主体。
  const detail = useAsyncData(
    () => (assessmentId ? getAssessment(assessmentId) : Promise.resolve(null)),
    [assessmentId, currentSpaceId],
    { enabled: Boolean(assessmentId) },
  );
  const names = useKnowledgeNames(Boolean(assessmentId));

  if (!assessmentId) {
    return (
      <div className="page">
        <EmptyState
          glyph="🔍"
          title="缺少测评 id"
          description="报告地址应为 /assessment/<id>/report。"
          action={
            <Link className="btn btn--ghost" to="/assessment">
              返回测评列表
            </Link>
          }
        />
      </div>
    );
  }

  const reloadAll = (): void => {
    report.reload();
    detail.reload();
  };

  const reportData = report.data;
  const reportError = report.error;
  const meta = detail.data;
  const kindInfo = kindMeta(reportData?.kind ?? meta?.kind);
  const statusInfo = statusMeta(reportData?.status ?? meta?.status);

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <p className="assessment-back">
            <Link to="/assessment">← 返回测评列表</Link>
          </p>
          <h1 className="page__title">{meta?.title ?? '测评报告'}</h1>
          <p className="page__subtitle">
            <span className={`badge badge--${kindInfo.tone} badge--sm`}>{kindInfo.label}</span>{' '}
            <span className={`badge badge--${statusInfo.tone} badge--sm`}>{statusInfo.label}</span>
            {reportData ? (
              <>
                {' '}
                · 生成于 {formatMoment(reportData.generated_at)} · 判分口径为规则判分（provisional）
              </>
            ) : null}
          </p>
        </div>
        <div className="row">
          <button
            type="button"
            className="btn btn--ghost"
            onClick={reloadAll}
            disabled={report.loading}
          >
            刷新
          </button>
          <Link className="btn btn--ghost" to={`/assessment/${assessmentId}`}>
            查看题目
          </Link>
        </div>
      </header>

      {report.loading ? <LoadingBlock label="加载测评报告…" /> : null}

      {!report.loading && reportError ? (
        hasErrorCode(reportError, 'assessment_report_not_ready') ? (
          <section className="card">
            <div className="card__header">
              <div>
                <h2 className="card__title">报告尚未生成</h2>
                <p className="card__subtitle">
                  后端返回 409 <code>{reportError.code}</code>：这份测评还没有交卷，报告只在交卷后生成。
                </p>
              </div>
            </div>
            <div className="notice notice--warn">
              请先回到作答页完成并交卷；交卷成功后会自动判分、写证据并生成报告。
            </div>
            <div className="row">
              <Link className="btn btn--primary" to={`/assessment/${assessmentId}`}>
                去作答 / 交卷
              </Link>
              <Link className="btn btn--ghost" to="/assessment">
                返回列表
              </Link>
            </div>
          </section>
        ) : (
          <ErrorState
            error={reportError}
            title="报告加载失败"
            onRetry={reloadAll}
            hint={
              reportError.status === 404 || reportError.status === 403
                ? '这份测评不存在，或不属于当前空间/账号。'
                : '确认后端已启动；若刚交卷，稍等片刻再刷新。'
            }
          />
        )
      ) : null}

      {reportData ? (
        <>
          <section className="card">
            <div className="card__header">
              <div>
                <h2 className="card__title">总分与正确率</h2>
                <p className="card__subtitle">
                  已判分 {reportData.graded_count} 题 · 待复核 {reportData.pending_review_count} 题 · 未答{' '}
                  {reportData.unanswered_count} 题
                  {reportData.expired ? ' · 超时交卷' : ''}
                </p>
              </div>
              <span
                className="badge badge--amber"
                title="V1：小样本 + 规则判分，未做统计校准，不构成最终能力结论"
              >
                {reportData.provisional ? 'provisional 初步结果' : '已校准'}
              </span>
            </div>

            <div className="assessment-score-row">
              <div className="assessment-score-hero">
                <span className="assessment-score-hero__value">{scoreText(reportData.total_score)}</span>
                <span className="muted">/ {scoreText(reportData.max_score)} 分</span>
              </div>
              <div className="assessment-kpis">
                <div className="assessment-kpi">
                  <span className="assessment-kpi__label">正确率</span>
                  <span className="assessment-kpi__value">{ratioText(reportData.accuracy)}</span>
                </div>
                <div className="assessment-kpi">
                  <span className="assessment-kpi__label">已判分</span>
                  <span className="assessment-kpi__value">{reportData.graded_count}</span>
                </div>
                <div className="assessment-kpi">
                  <span className="assessment-kpi__label">待复核</span>
                  <span className="assessment-kpi__value">{reportData.pending_review_count}</span>
                </div>
                <div className="assessment-kpi">
                  <span className="assessment-kpi__label">未作答</span>
                  <span className="assessment-kpi__value">{reportData.unanswered_count}</span>
                </div>
              </div>
            </div>

            {reportData.provisional ? (
              <p className="muted assessment-hint">
                本报告由 10–20 道题的样本 + 规则判分得到（<code>provisional=true</code>）：知识点掌握度是
                基于作答的粗略估计，不能替代长期跟踪。待复核题目不计入正确率。
              </p>
            ) : null}
          </section>

          <section className="card">
            <div className="card__header">
              <div>
                <h2 className="card__title">知识点掌握变化</h2>
                <p className="card__subtitle">
                  对比该账号上一次能力结果（<code>before_score</code>）；首次评估时 before 为空。
                </p>
              </div>
            </div>

            {reportData.knowledge_changes.length === 0 ? (
              <EmptyState
                glyph="🧩"
                title="没有可归因的知识点变化"
                description="题目未关联知识点，或本次全部待复核/未作答。"
                compact
              />
            ) : (
              <ul className="assessment-change-list">
                {reportData.knowledge_changes.map((change) => (
                  <KnowledgeChangeRow
                    key={change.knowledge_point_id}
                    change={change}
                    name={knowledgeLabel(names.names, change.knowledge_point_id)}
                  />
                ))}
              </ul>
            )}
          </section>

          <div className="grid-2">
            <section className="card">
              <div className="card__header">
                <div>
                  <h2 className="card__title">能力雷达</h2>
                  <p className="card__subtitle">按知识点聚合的掌握概率（V1：知识点即能力维度）。</p>
                </div>
              </div>
              {reportData.capability_radar.length === 0 ? (
                <EmptyState glyph="📡" title="暂无雷达数据" description="本次没有已判分的知识点维度。" compact />
              ) : (
                <ul className="assessment-radar">
                  {reportData.capability_radar.map((point) => (
                    <RadarRow
                      key={point.capability_id}
                      point={point}
                      name={knowledgeLabel(names.names, point.capability_id)}
                    />
                  ))}
                </ul>
              )}
            </section>

            <section className="card">
              <div className="card__header">
                <div>
                  <h2 className="card__title">薄弱点</h2>
                  <p className="card__subtitle">正确率低于 60% 的知识点，优先补这一块。</p>
                </div>
              </div>
              {reportData.weak_points.length === 0 ? (
                <EmptyState
                  glyph="✅"
                  title="没有低分知识点"
                  description="本次已判分的知识点都高于薄弱阈值。"
                  compact
                />
              ) : (
                <ul className="assessment-radar">
                  {reportData.weak_points.map((point) => (
                    <RadarRow
                      key={`weak-${point.capability_id}`}
                      point={point}
                      name={knowledgeLabel(names.names, point.capability_id)}
                      tone="weak"
                    />
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section className="card">
            <div className="card__header">
              <div>
                <h2 className="card__title">口径与下一步</h2>
                <p className="card__subtitle">报告字段与后端契约一一对应，前端不做二次计算。</p>
              </div>
            </div>
            <ul className="assessment-notes">
              <li>
                <strong>总分</strong>：已判分客观题的得分之和（每题 1 分，等权）；未答与待复核不计分。
              </li>
              <li>
                <strong>正确率</strong>：已判分题目中答对的比例；样本小于 10 题时波动很大。
              </li>
              <li>
                <strong>掌握变化</strong>：<code>after_score</code> 为本次更新后的掌握估计，
                <code>delta</code> 相对上一次能力结果；缺失表示首次评估。
              </li>
              <li>
                <strong>provisional</strong>：V1 不做统计校准，薄弱点与雷达只作选题参考。
              </li>
              <li>
                下一步：把薄弱点加入复习计划，或用「练习」模块针对知识点做一次延迟复测。
              </li>
            </ul>
            <div className="row">
              <Link className="btn btn--ghost" to="/practice">
                去练习
              </Link>
              <Link className="btn btn--ghost" to="/assessment">
                返回测评列表
              </Link>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}

// ------------------------------------------------------------------ 子组件

function KnowledgeChangeRow({ change, name }: { change: KnowledgeChange; name: string }): ReactElement {
  const before = typeof change.before_score === 'number' ? scorePercent(change.before_score) : null;
  const after = scorePercent(change.after_score);
  const improved = typeof change.delta === 'number' && change.delta > 0;
  const declined = typeof change.delta === 'number' && change.delta < 0;

  return (
    <li className="assessment-change">
      <div className="assessment-change__head">
        <strong>{name}</strong>
        <span className="muted">
          {change.correct} / {change.total} 题正确 · 正确率 {ratioText(change.accuracy)}
        </span>
      </div>
      <div className="assessment-change__bars">
        {before !== null ? (
          <div className="assessment-bar-row">
            <span className="assessment-bar-row__label">之前</span>
            <div className="assessment-bar assessment-bar--muted">
              <span className="assessment-bar__fill" style={{ width: `${before}%` }} />
            </div>
            <span className="assessment-bar-row__value">{Math.round(before)}%</span>
          </div>
        ) : null}
        <div className="assessment-bar-row">
          <span className="assessment-bar-row__label">本次</span>
          <div className="assessment-bar">
            <span
              className={`assessment-bar__fill${
                improved ? ' assessment-bar__fill--up' : declined ? ' assessment-bar__fill--down' : ''
              }`}
              style={{ width: `${after}%` }}
            />
          </div>
          <span className="assessment-bar-row__value">{Math.round(after)}%</span>
        </div>
      </div>
      <p className="assessment-change__delta">
        {change.delta === null ? (
          <span className="badge badge--outline badge--sm">首次评估</span>
        ) : (
          <span className={`badge badge--sm ${improved ? 'badge--emerald' : declined ? 'badge--amber' : 'badge--slate'}`}>
            变化 {deltaText(change.delta)}
          </span>
        )}
      </p>
    </li>
  );
}

function RadarRow({
  point,
  name,
  tone = 'normal',
}: {
  point: CapabilityRadarPoint;
  name: string;
  tone?: 'normal' | 'weak';
}): ReactElement {
  const percent = scorePercent(point.score);
  return (
    <li className="assessment-radar__row">
      <div className="assessment-radar__head">
        <span className="assessment-radar__name">{name}</span>
        <span className="assessment-radar__meta">
          {point.correct} / {point.total} 题 · 不确定性 {Math.round(point.uncertainty * 100) / 100}
        </span>
      </div>
      <div className="assessment-radar__bar-wrap">
        <div className={`assessment-bar${tone === 'weak' ? ' assessment-bar--weak' : ''}`}>
          <span className="assessment-bar__fill" style={{ width: `${percent}%` }} />
        </div>
        <span className="assessment-radar__value">{Math.round(percent)}%</span>
        <MasteryBadge level={point.level} size="sm" />
      </div>
    </li>
  );
}