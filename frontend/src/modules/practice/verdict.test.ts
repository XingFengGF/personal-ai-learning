/**
 * B2 回归：提交后的「判分 + 证据分类」口径。
 *
 * 对应验收条：
 * - 「提交后呈现判分及证据分类」；
 * - 「看过解析后答对显示辅助证据」。
 */
import { describe, expect, it } from 'vitest';

import { describeVerdict } from './verdict';

describe('describeVerdict：答对不等于独立掌握', () => {
  it('E1 独立作答 + 没看解析 → 独立证据', () => {
    const verdict = describeVerdict({
      isCorrect: true,
      evidenceType: 'E1',
      viewedSolutionBeforeAnswer: false,
    });
    expect(verdict.correct).toBe(true);
    expect(verdict.evidenceClass).toBe('independent');
    expect(verdict.classBadge).toBe('独立证据');
    expect(verdict.classLabel).toContain('E1');
    expect(verdict.classLabel).toContain('独立作答');
  });

  it('E4 延迟复测 → 独立证据', () => {
    const verdict = describeVerdict({
      isCorrect: true,
      evidenceType: 'E4',
      viewedSolutionBeforeAnswer: false,
    });
    expect(verdict.evidenceClass).toBe('independent');
  });

  it('E3 看解析后答对 → 辅助证据，且说明不计入独立掌握', () => {
    const verdict = describeVerdict({
      isCorrect: true,
      evidenceType: 'E3',
      viewedSolutionBeforeAnswer: true,
    });
    expect(verdict.correct).toBe(true);
    expect(verdict.evidenceClass).toBe('assisted');
    expect(verdict.classBadge).toBe('辅助证据');
    expect(verdict.note).toContain('不计入独立掌握');
    expect(verdict.note).toContain('看过解析');
  });

  it('后端硬规则：即使证据类型是 E1，只要看过解析也不算独立', () => {
    const verdict = describeVerdict({
      isCorrect: true,
      evidenceType: 'E1',
      viewedSolutionBeforeAnswer: true,
    });
    expect(verdict.evidenceClass).toBe('assisted');
  });

  it('E6 项目自评 / E2 轻提示 → 辅助证据（类型本身就不算独立）', () => {
    for (const code of ['E6', 'E2']) {
      const verdict = describeVerdict({
        isCorrect: true,
        evidenceType: code,
        viewedSolutionBeforeAnswer: false,
      });
      expect(verdict.evidenceClass, code).toBe('assisted');
      expect(verdict.note, code).toContain('不计入独立掌握');
    }
  });

  it('答错不改变证据分类：分类说的是「怎么答的」，判分说的是「答对没有」', () => {
    const verdict = describeVerdict({
      isCorrect: false,
      evidenceType: 'E1',
      viewedSolutionBeforeAnswer: false,
    });
    expect(verdict.correct).toBe(false);
    expect(verdict.evidenceClass).toBe('independent');
  });

  it('独立 / 辅助两种分类的 badge 文案不同（前端不会把两者画成一样）', () => {
    const independent = describeVerdict({
      isCorrect: true,
      evidenceType: 'E1',
      viewedSolutionBeforeAnswer: false,
    });
    const assisted = describeVerdict({
      isCorrect: true,
      evidenceType: 'E3',
      viewedSolutionBeforeAnswer: true,
    });
    expect(independent.classBadge).not.toBe(assisted.classBadge);
    expect(independent.note).not.toBe(assisted.note);
  });
});