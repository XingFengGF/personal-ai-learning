/**
 * settings 模块 · 空间策略的可编辑子区块。
 *
 * 每个区块自己管草稿：父组件只负责「读值 / 发 PUT / 展示结果」，这样保存某一段
 * 不会重置其它段还没提交的编辑（草稿只按**自己那段**的值重新播种）。
 */
import { useEffect, useMemo, useState } from 'react';
import type { ReactElement } from 'react';

import type { ConfigIssue } from './policyApi';
import {
  CAPACITY_FIELDS,
  HINT_LEVELS,
  SOLUTION_VIEW_OPTIONS,
  TUTOR_POLICIES,
  TUTOR_POLICY_OPTIONS,
  aqseDraft,
  aqsePatch,
  asRecord,
  capacityDraft,
  capacityPatch,
  egressDraft,
  egressPatch,
  prettyJson,
  readBool,
  readString,
  tutorDraft,
  tutorPatch,
} from './policyValues';
import type {
  AqseDraft,
  CapacityDraft,
  EgressDraft,
  JsonRecord,
  TutorDraft,
} from './policyValues';

/** 三个可编辑表单共用的 props（``onSave`` 只收补丁，段名由父组件绑定）。 */
export interface EditableBlockProps {
  /** 该段当前生效值（后端 ``GET /platform/config/{section}`` 的 ``value``）。 */
  value: JsonRecord;
  /** ``false`` = 只读（非 owner/admin）。 */
  editable: boolean;
  saving: boolean;
  /** 422 解析出的字段级问题。 */
  issues: ConfigIssue[];
  /** 一句话错误（403 / 网络 / 5xx）。与 ``issues`` 互斥出现。 */
  error: string | null;
  onSave: (patch: JsonRecord) => void;
}

/** 422 字段级明细 + 一句话错误；没有错误时返回 ``null``。 */
export function IssuesNotice({
  issues,
  error,
}: {
  issues: ConfigIssue[];
  error: string | null;
}): ReactElement | null {
  if (!error && issues.length === 0) return null;
  return (
    <div className="notice notice--danger" role="alert">
      {issues.length > 0 ? (
        <p>
          <strong>配置校验未通过（422 config_schema_invalid）</strong>
          <span className="muted">
            {' '}
            · 字段取自后端 <code>details.fields</code> / <code>details.errors</code>：
          </span>
        </p>
      ) : error ? (
        <p>{error}</p>
      ) : null}
      {issues.length > 0 ? (
        <>
          {/* 后端 ``details.fields`` 就是 errors[].path 的列表，这里并排给出便于直接对字段。 */}
          <p className="settings-policy__fields">
            <span className="muted">出错字段（details.fields）：</span>
            <code>{issues.map((issue) => issue.path).join('、')}</code>
          </p>
          <ul className="settings-policy__issues">
            {issues.map((issue, index) => (
              <li key={`${issue.path}-${index}`}>
                <code>{issue.path}</code> — {issue.message}
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {error && issues.length > 0 ? <p className="muted">{error}</p> : null}
    </div>
  );
}

function SaveRow({
  saving,
  dirty,
  blocked,
  editable,
  onSave,
}: {
  saving: boolean;
  dirty: boolean;
  blocked: boolean;
  editable: boolean;
  onSave: () => void;
}): ReactElement {
  return (
    <div className="row settings-policy__actions">
      <button
        type="button"
        className="btn btn--primary btn--sm"
        disabled={!editable || saving || blocked || !dirty}
        onClick={onSave}
      >
        {saving ? '保存中…' : '保存本段'}
      </button>
      <span className="muted">
        {!editable
          ? '只读：需要 space 管理员（owner/admin）'
          : blocked
            ? '请先修正下方提示'
            : dirty
              ? '改动会热更生效并记录一个新版本'
              : '没有改动'}
      </span>
    </div>
  );
}

/** 「当前生效值不在推荐枚举内」时的提示（预设 profile 可能写入其它值）。 */
function UnknownValueHint({ current }: { current: string | null }): ReactElement | null {
  if (!current) return null;
  return (
    <p className="field__hint">
      当前生效值 <code>{current}</code> 不在前端推荐枚举内（可能来自预设 profile）；
      未改动时不会被覆盖，后端 schema 仍是最终裁判。
    </p>
  );
}

// -------------------------------------------------------------------- tutor

export function TutorForm(props: EditableBlockProps): ReactElement {
  const { value, editable, saving, issues, error, onSave } = props;
  const [draft, setDraft] = useState<TutorDraft>(() => tutorDraft(value));
  useEffect(() => {
    setDraft(tutorDraft(value));
  }, [value]);

  const result = useMemo(() => tutorPatch(draft, value), [draft, value]);
  const dirty = Object.keys(result.patch).length > 0;
  const blocked = result.problems.length > 0;

  const currentPolicy = readString(value, 'policy');
  const currentView = readString(value, 'solution_view');
  const knownPolicy =
    currentPolicy !== null && (TUTOR_POLICIES as readonly string[]).includes(currentPolicy);
  const knownView =
    currentView !== null && SOLUTION_VIEW_OPTIONS.some((option) => option.value === currentView);
  /** 草稿值不在推荐枚举里时才补一个选项，否则下拉会出现重复项。 */
  const draftPolicyKnown = TUTOR_POLICY_OPTIONS.some((option) => option.value === draft.policy);
  const draftViewKnown = SOLUTION_VIEW_OPTIONS.some((option) => option.value === draft.solutionView);

  return (
    <div className="settings-policy__block">
      <div className="settings-policy__block-head">
        <h3 className="settings-policy__title">导师策略 <code>tutor</code></h3>
        <span className="muted">PUT /platform/config/tutor</span>
      </div>

      <div className="settings-form__grid">
        <div className="field">
          <label htmlFor="settings-policy-hint-level">max_hint_level（提示最深到 L 几）</label>
          <select
            id="settings-policy-hint-level"
            className="select"
            value={draft.maxHintLevel}
            disabled={!editable}
            onChange={(event) => setDraft({ ...draft, maxHintLevel: event.target.value })}
          >
            {HINT_LEVELS.map((level) => (
              <option key={level} value={String(level)}>
                {level}
                {level === 0 ? '（只给结论式提示）' : level === 4 ? '（最详细）' : ''}
              </option>
            ))}
          </select>
          <p className="field__hint">0~4，后端硬上下界；超过封顶的求助走降级话术。</p>
        </div>

        <div className="field">
          <label htmlFor="settings-policy-tutor-policy">policy（提示阶梯策略）</label>
          <select
            id="settings-policy-tutor-policy"
            className="select"
            value={draft.policy}
            disabled={!editable}
            onChange={(event) => setDraft({ ...draft, policy: event.target.value })}
          >
            {TUTOR_POLICY_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
            {draftPolicyKnown ? null : (
              <option value={draft.policy}>{draft.policy}（当前值）</option>
            )}
          </select>
          {knownPolicy ? null : <UnknownValueHint current={currentPolicy} />}
        </div>

        <div className="field">
          <label htmlFor="settings-policy-solution-view">solution_view（何时可看解析）</label>
          <select
            id="settings-policy-solution-view"
            className="select"
            value={draft.solutionView}
            disabled={!editable}
            onChange={(event) => setDraft({ ...draft, solutionView: event.target.value })}
          >
            {SOLUTION_VIEW_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
            {draftViewKnown ? null : (
              <option value={draft.solutionView}>{draft.solutionView}（当前值）</option>
            )}
          </select>
          {knownView ? null : <UnknownValueHint current={currentView} />}
        </div>
      </div>

      {blocked ? (
        <ul className="settings-policy__problems" role="alert">
          {result.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      <IssuesNotice issues={issues} error={error} />

      <SaveRow
        saving={saving}
        dirty={dirty}
        blocked={blocked}
        editable={editable}
        onSave={() => onSave(result.patch)}
      />
    </div>
  );
}

// --------------------------------------------------------------------- aqse

export function AqseForm(props: EditableBlockProps): ReactElement {
  const { value, editable, saving, issues, error, onSave } = props;
  const [draft, setDraft] = useState<AqseDraft>(() => aqseDraft(value));
  useEffect(() => {
    setDraft(aqseDraft(value));
  }, [value]);

  const result = useMemo(() => aqsePatch(draft, value), [draft, value]);
  const dirty = Object.keys(result.patch).length > 0;
  const blocked = result.problems.length > 0;

  return (
    <div className="settings-policy__block">
      <div className="settings-policy__block-head">
        <h3 className="settings-policy__title">出题难度 <code>aqse</code></h3>
        <span className="muted">PUT /platform/config/aqse</span>
      </div>

      <div className="settings-form__grid">
        <div className="field">
          <label htmlFor="settings-policy-difficulty-low">difficulty_range · 下界</label>
          <input
            id="settings-policy-difficulty-low"
            className="input"
            type="number"
            min={0}
            max={1}
            step={0.05}
            value={draft.low}
            disabled={!editable}
            onChange={(event) => setDraft({ ...draft, low: event.target.value })}
          />
          <p className="field__hint">0~1；下界不能大于上界。</p>
        </div>

        <div className="field">
          <label htmlFor="settings-policy-difficulty-high">difficulty_range · 上界</label>
          <input
            id="settings-policy-difficulty-high"
            className="input"
            type="number"
            min={0}
            max={1}
            step={0.05}
            value={draft.high}
            disabled={!editable}
            onChange={(event) => setDraft({ ...draft, high: event.target.value })}
          />
          <p className="field__hint">两项一起提交为 <code>[low, high]</code>。</p>
        </div>

        <div className="field">
          <label htmlFor="settings-policy-cooldown">cooldown_days（同一知识点冷却天数）</label>
          <input
            id="settings-policy-cooldown"
            className="input"
            type="number"
            min={0}
            max={365}
            step={1}
            value={draft.cooldownDays}
            disabled={!editable}
            onChange={(event) => setDraft({ ...draft, cooldownDays: event.target.value })}
          />
          <p className="field__hint">0~365；后端 aqse schema 未声明该键，按原值落库。</p>
        </div>
      </div>

      {blocked ? (
        <ul className="settings-policy__problems" role="alert">
          {result.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      <IssuesNotice issues={issues} error={error} />

      <SaveRow
        saving={saving}
        dirty={dirty}
        blocked={blocked}
        editable={editable}
        onSave={() => onSave(result.patch)}
      />
    </div>
  );
}

// ----------------------------------------------------------------- capacity

export function CapacityForm(props: EditableBlockProps): ReactElement {
  const { value, editable, saving, issues, error, onSave } = props;
  const [draft, setDraft] = useState<CapacityDraft>(() => capacityDraft(value));
  useEffect(() => {
    setDraft(capacityDraft(value));
  }, [value]);

  const result = useMemo(() => capacityPatch(draft, value), [draft, value]);
  const dirty = Object.keys(result.patch).length > 0;
  const blocked = result.problems.length > 0;

  return (
    <div className="settings-policy__block">
      <div className="settings-policy__block-head">
        <h3 className="settings-policy__title">每日容量 <code>capacity</code></h3>
        <span className="muted">PUT /platform/config/capacity</span>
      </div>

      <div className="settings-form__grid">
        {CAPACITY_FIELDS.map((field) => (
          <div className="field" key={field.key}>
            <label htmlFor={`settings-policy-${field.key}`}>
              {field.label}
            </label>
            <input
              id={`settings-policy-${field.key}`}
              className="input"
              type="number"
              min={field.min}
              max={field.max}
              step={1}
              placeholder={field.placeholder}
              value={draft[field.draft]}
              disabled={!editable}
              onChange={(event) => setDraft({ ...draft, [field.draft]: event.target.value })}
            />
            <p className="field__hint">{field.hint}</p>
          </div>
        ))}
      </div>

      {blocked ? (
        <ul className="settings-policy__problems" role="alert">
          {result.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      <IssuesNotice issues={issues} error={error} />

      <SaveRow
        saving={saving}
        dirty={dirty}
        blocked={blocked}
        editable={editable}
        onSave={() => onSave(result.patch)}
      />
    </div>
  );
}

// ----------------------------------------------------------- external_egress

/** ``allow_list[]`` 的只读展示：``channel / pii_policy / purpose[]``。 */
function AllowListRows({ allowList }: { allowList: unknown[] }): ReactElement {
  const rows = allowList.map((raw) => asRecord(raw));
  return (
    <ul className="settings-policy__allow">
      {rows.map((row, index) => {
        const channel = row ? readString(row, 'channel') : null;
        const pii = row ? readString(row, 'pii_policy') : null;
        const purposeRaw = row ? row['purpose'] : null;
        const purpose = Array.isArray(purposeRaw)
          ? purposeRaw.filter((item): item is string => typeof item === 'string')
          : [];
        return (
          <li key={`${channel ?? 'row'}-${index}`}>
            <span className="badge badge--sky badge--sm">{channel ?? '未知通道'}</span>
            <span className={
              pii === 'block' ? 'badge badge--amber badge--sm' : 'badge badge--emerald badge--sm'
            }>
              {pii === 'block' ? 'block（禁止出网）' : pii === 'scrub_required' ? 'scrub_required（先脱敏）' : (pii ?? 'pii_policy 未声明')}
            </span>
            <span className="muted">
              {purpose.length > 0 ? `用途：${purpose.join(' / ')}` : '用途未声明'}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function EgressForm(props: EditableBlockProps): ReactElement {
  const { value, editable, saving, issues, error, onSave } = props;
  const [draft, setDraft] = useState<EgressDraft>(() => egressDraft(value));
  useEffect(() => {
    setDraft(egressDraft(value));
  }, [value]);

  const result = useMemo(() => egressPatch(draft, value), [draft, value]);
  const dirty = Object.keys(result.patch).length > 0;

  const allowListRaw = value['allow_list'];
  const allowList = Array.isArray(allowListRaw) ? allowListRaw : [];
  const denyByDefault = readBool(value, 'deny_by_default');

  return (
    <div className="settings-policy__block">
      <div className="settings-policy__block-head">
        <h3 className="settings-policy__title">外部出网 <code>external_egress</code></h3>
        <span className="muted">PUT /platform/config/external_egress</span>
      </div>

      <label className="checkbox settings-policy__switch">
        <input
          type="checkbox"
          checked={draft.denyByDefault}
          disabled={!editable}
          onChange={(event) => setDraft({ denyByDefault: event.target.checked })}
        />
        <span>
          <strong>deny_by_default</strong>：未列入白名单的出网通道一律拒绝
          {denyByDefault === null ? (
            <span className="badge badge--outline badge--sm">未声明（按拒绝处理）</span>
          ) : (
            <span
              className={
                denyByDefault ? 'badge badge--emerald badge--sm' : 'badge badge--amber badge--sm'
              }
            >
              生效值：{denyByDefault ? 'true' : 'false'}
            </span>
          )}
        </span>
      </label>

      <div className="settings-policy__readonly">
        <p className="settings-policy__readonly-title">
          allow_list（只读 · 共 {allowList.length} 条）
        </p>
        <p className="muted">
          白名单定义「哪些通道允许带数据出网、需不需要先脱敏、用途是什么」。本页只展示，
          修改需走配置发布流程（本页不改 allow_list，避免误删脱敏要求）。
        </p>
        {allowList.length > 0 ? (
          <AllowListRows allowList={allowList} />
        ) : (
          <p className="muted">（空：在 deny_by_default=true 下等于所有外部通道都被拒绝）</p>
        )}
        <details className="settings-policy__json">
          <summary>查看 allow_list 原始 JSON</summary>
          <pre className="settings-code">{prettyJson(allowListRaw ?? [])}</pre>
        </details>
      </div>

      <IssuesNotice issues={issues} error={error} />

      <SaveRow
        saving={saving}
        dirty={dirty}
        blocked={result.problems.length > 0}
        editable={editable}
        onSave={() => onSave(result.patch)}
      />
    </div>
  );
}