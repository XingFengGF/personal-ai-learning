/**
 * 提交作答后「判分 + 证据分类」的展示口径（B2 的验收点之一）。
 *
 * 三件事必须分开说清楚，不能糊成一句「对/错」：
 *
 * 1. **判分**：``is_correct`` 由后端回传（前端提交前用 ``judge.ts`` 本地比对，
 *    但提交前不展示，避免边答边试错污染证据）；
 * 2. **证据分类**：是否算「独立证据」。后端六档表里 E1/E4/E5 是独立作答，
 *    E2（轻提示）/E3（看解析）/E6（项目自评）都不算；并且只要
 *    ``viewed_solution_before_answer === true`` 就一律不算独立（后端硬规则）；
 * 3. **辅助证据**：看过解析之后答对，是「辅助证据」——它证明你接触过，
 *    不证明你独立掌握，所以既不能显示成「答对加分」，也不能当成独立掌握。
 *
 * 这个函数是纯函数，方便用 fixture 做回归（见 ``verdict.test.ts``）。
 */
import { evidenceLabel, isIndependent } from './evidence';

/** 证据分类：独立 / 辅助。 */
export type EvidenceClass = 'independent' | 'assisted';

export interface VerdictView {
  /** 后端判定本次是否答对。 */
  correct: boolean;
  /** 证据分类。 */
  evidenceClass: EvidenceClass;
  /** badge 上的短标签：「独立证据」/「辅助证据」。 */
  classBadge: string;
  /** 一句话说明（含证据类型代码与中文名）。 */
  classLabel: string;
  /** 分类对掌握度意味着什么。 */
  note: string;
}

/**
 * 把一条 ``AttemptEvent`` 的判分字段翻译成展示口径。
 *
 * 判定顺序：先看后端硬规则（看过解析 ⇒ 不算独立），再看证据类型是否属于
 * E1/E4/E5。两者都满足才算独立证据。
 */
export function describeVerdict(input: {
  isCorrect: boolean;
  evidenceType: string;
  viewedSolutionBeforeAnswer: boolean;
}): VerdictView {
  const independent =
    isIndependent(input.evidenceType) && !input.viewedSolutionBeforeAnswer;
  const label = evidenceLabel(input.evidenceType);

  if (independent) {
    return {
      correct: input.isCorrect,
      evidenceClass: 'independent',
      classBadge: '独立证据',
      classLabel: `独立证据 · ${input.evidenceType} ${label}`,
      note: '没有提示、没有看解析，计入独立掌握。',
    };
  }

  return {
    correct: input.isCorrect,
    evidenceClass: 'assisted',
    classBadge: '辅助证据',
    classLabel: `辅助证据 · ${input.evidenceType} ${label}`,
    note: input.viewedSolutionBeforeAnswer
      ? '作答前看过解析，即使答对也只证明「接触过」，不计入独立掌握；后端会安排变式或复测。'
      : '该证据类型本身不计入独立掌握（E2 轻提示 / E3 看解析 / E6 项目自评）。',
  };
}