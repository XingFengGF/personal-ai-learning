import type { ReactElement } from 'react';

import type { MasteryLevel } from '../api/types';

interface MasteryMeta {
  value: MasteryLevel;
  label: string;
  /** 0–4，用于比较「升/降级」。 */
  rank: number;
  tone: string;
  /** 一句话解释，给 tooltip / 详情页用。 */
  hint: string;
}

export const MASTERY_LEVELS: readonly MasteryMeta[] = [
  { value: 'unmastered', label: '未掌握', rank: 0, tone: 'slate', hint: '证据不足或尚未开始' },
  { value: 'preliminary', label: '初步理解', rank: 1, tone: 'amber', hint: '有过接触（含提示后作答）' },
  { value: 'basic', label: '基本掌握', rank: 2, tone: 'sky', hint: '独立证据 ≥3 且后验 ≥0.70' },
  { value: 'proficient', label: '熟练掌握', rank: 3, tone: 'emerald', hint: '独立证据 ≥4 且经过延迟复测' },
  { value: 'transfer', label: '迁移掌握', rank: 4, tone: 'violet', hint: '熟练 + 60 天内变式通过' },
];

const BY_VALUE = new Map<string, MasteryMeta>(MASTERY_LEVELS.map((item) => [item.value, item]));

export function masteryMeta(level: string | null | undefined): MasteryMeta {
  const fallback = MASTERY_LEVELS[0] as MasteryMeta;
  if (!level) return fallback;
  return BY_VALUE.get(level) ?? fallback;
}

/** 五级状态的等级差：1 = 升级，-1 = 降级，0 = 不变。 */
export function masteryDelta(before: string | null | undefined, after: string | null | undefined): number {
  return masteryMeta(after).rank - masteryMeta(before).rank;
}

export function MasteryBadge({
  level,
  size = 'md',
}: {
  level: string | null | undefined;
  size?: 'sm' | 'md';
}): ReactElement {
  const meta = masteryMeta(level);
  return (
    <span
      className={`badge badge--${meta.tone}${size === 'sm' ? ' badge--sm' : ''}`}
      title={meta.hint}
    >
      {meta.label}
    </span>
  );
}

/** 后验掌握概率的进度条（0–1）。 */
export function MasteryBar({ probability }: { probability: number }): ReactElement {
  const clamped = Math.max(0, Math.min(1, probability));
  return (
    <div
      className="mastery-bar"
      role="img"
      aria-label={`掌握概率 ${Math.round(clamped * 100)}%`}
    >
      <span className="mastery-bar__fill" style={{ width: `${clamped * 100}%` }} />
    </div>
  );
}