/** 证据类型 / 提示等级 / 权重来源的展示文案（严格对齐项目书 4.2 六档表）。 */
import type { EvidenceType, HintLevel, WeightSource } from '../../kernel/api/types';

/**
 * E6 的两种口径与后端 ``modules/attempts/evidence.py`` 完全一致：
 *
 * - ``is_objective_evidence(step_records)`` 只在 ``step_records.objective`` 或
 *   ``step_records.auto_graded`` 显式为 ``True`` 时返回 True，此时用六档表的 0.85；
 * - 其余情况（包括完全不传 ``step_records``）一律按主观自评 0.60 入账。
 *
 * practice 页没有「沙箱 / 自动判分」结果可提交（``judge.ts`` 只是答案文本比对，
 * 不等于 E6 的客观判分），所以前端**只展示 0.60**，不虚构 0.85 的预期。
 * 若以后接入客观判分，提交时带上 ``step_records: { objective: true }`` 即可。
 */
export const E6_OBJECTIVE_WEIGHT = 0.85;
export const E6_SUBJECTIVE_WEIGHT = 0.6;

/** E6 选项在作答页的补充说明。 */
export const E6_SUBJECTIVE_NOTE =
  `E6 按主观成果自评入账 ${E6_SUBJECTIVE_WEIGHT.toFixed(2)}：` +
  `本页不发送 step_records，后端不会给 ${E6_OBJECTIVE_WEIGHT.toFixed(2)} 的客观判分权重。`;

export interface EvidenceOption {
  value: EvidenceType;
  label: string;
  /** 后端实际入账的 V1 基础权重（前端只展示，真正写入的值以后端返回为准）。 */
  weight: number;
  hint: string;
}

export const EVIDENCE_OPTIONS: readonly EvidenceOption[] = [
  { value: 'E1', label: '独立作答', weight: 1.0, hint: '没有提示、没有看解析' },
  { value: 'E5', label: '变式/迁移', weight: 0.95, hint: '同考点不同题，独立完成' },
  { value: 'E4', label: '延迟复测', weight: 0.9, hint: '隔一段时间后重做' },
  {
    value: 'E6',
    label: '项目/实践 · 主观自评',
    weight: E6_SUBJECTIVE_WEIGHT,
    hint: '客观判分 0.85 需 step_records.objective=true；本页按主观自评 0.60 入账',
  },
  { value: 'E2', label: '轻提示后', weight: 0.4, hint: '看过一级提示后完成，不计入独立掌握' },
  { value: 'E3', label: '讲解/看解析后', weight: 0.2, hint: '仅证明已接触，强制触发变式/复测' },
];

export const HINT_OPTIONS: ReadonlyArray<{ value: HintLevel; label: string }> = [
  { value: 'L0', label: 'L0 · 无提示' },
  { value: 'L1', label: 'L1 · 提示题干关键点' },
  { value: 'L2', label: 'L2 · 提示方法（记为 E3）' },
  { value: 'L3', label: 'L3 · 逐层讲解（记为 E3）' },
  { value: 'L4', label: 'L4 · 完整解答（记为 E3）' },
];

const EVIDENCE_BY_VALUE = new Map(EVIDENCE_OPTIONS.map((item) => [item.value, item]));

export function evidenceLabel(code: string): string {
  if (code.startsWith('E') && EVIDENCE_BY_VALUE.has(code as EvidenceType)) {
    return EVIDENCE_BY_VALUE.get(code as EvidenceType)?.label ?? code;
  }
  return code;
}

export function hintLabel(level: string): string {
  return HINT_OPTIONS.find((item) => item.value === level)?.label ?? level;
}

const WEIGHT_SOURCE_LABELS: Record<WeightSource, string> = {
  v1_prior: 'V1 经验权重（六档表）',
  degraded: '降级权重（基础权重 − 0.10）',
  calibrated: '校准权重（V2 统计反推）',
};

export function weightSourceLabel(source: string): string {
  return WEIGHT_SOURCE_LABELS[source as WeightSource] ?? source;
}

/** 这些证据类型才算「独立掌握」，用于界面提示。 */
export const INDEPENDENT_TYPES: readonly EvidenceType[] = ['E1', 'E4', 'E5'];

export function isIndependent(code: string): boolean {
  return (INDEPENDENT_TYPES as readonly string[]).includes(code);
}

// ------------------------------------------------------------ 自动判定（选题来源）

/** 题目的来源：到期复习 / AQSE 新题 / 题库随机回退。 */
export type PracticeSource = 'review' | 'new' | 'fallback';

const PRACTICE_SOURCE_LABELS: Record<PracticeSource, string> = {
  review: '到期复习',
  new: '新题',
  fallback: '随机',
};

/** URL 里的 ``source`` 参数 → :type:`PracticeSource`；不认识的值当作「手动选题」。 */
export function parsePracticeSource(raw: string | null): PracticeSource | null {
  return raw === 'review' || raw === 'new' || raw === 'fallback' ? raw : null;
}

export function practiceSourceLabel(source: PracticeSource): string {
  return PRACTICE_SOURCE_LABELS[source];
}

/**
 * 证据类型不再由用户手选，按「题目从哪来」自动判定：
 *
 * - 到期复习（``review``）→ **E4**（延迟复测，0.90）；
 * - 新题 / 随机回退 / 手动 → **E1**（独立作答，1.00）；
 * - 但「作答前看过解析」仍然强制 **E3**（后端硬规则：看过解析不得 E1/E4/E5）。
 *
 * 提示等级固定 ``L0``（本页不再提供提示），因此不会触发「L2+ ⇒ E3」的约束。
 */
export function autoEvidenceType(
  source: PracticeSource | null,
  viewedSolution: boolean,
): EvidenceType {
  if (viewedSolution) return 'E3';
  return source === 'review' ? 'E4' : 'E1';
}

/** 本页固定的提示等级（不再给用户选）。 */
export const FIXED_HINT_LEVEL: HintLevel = 'L0';

/** 提交作答时携带的预期时长（2 分钟），用于后端做时长偏差判断。 */
export const EXPECTED_DURATION_MS = 120_000;