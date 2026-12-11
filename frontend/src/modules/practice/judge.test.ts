/**
 * B2 回归：本地判分的**降级**行为。
 *
 * 后端 ``QuestionOut`` 目前把 ``answer`` / ``solution_steps`` 一并返回给取题方
 * （``backend/app/modules/questions/schemas.py:61-79``）。B2 的验收要求「学生取题
 * 响应无标准答案」，一旦 A3 契约把 ``answer`` 摘掉，前端不能再假设它一定存在，
 * 必须干净地退化成「无法自动判分 → 用户自评」，而不是抛异常白屏。
 */
import { describe, expect, it } from 'vitest';

import { judgeAnswer } from './judge';

describe('judgeAnswer：answer 缺失时退化，而不是崩', () => {
  it('undefined / null / 数组 → 不可判分', () => {
    for (const value of [undefined, null, [], 'answer', 42]) {
      const result = judgeAnswer(value, '2');
      expect(result.gradable, String(value)).toBe(false);
      expect(result.correct).toBe(false);
      expect(result.expected).toBeNull();
    }
  });

  it('空对象（后端把答案摘成 {}）→ 不可判分', () => {
    expect(judgeAnswer({}, '2').gradable).toBe(false);
  });
});

describe('judgeAnswer：可判分时的比对口径', () => {
  it('单值精确匹配', () => {
    const result = judgeAnswer({ value: '2' }, '2');
    expect(result.gradable).toBe(true);
    expect(result.correct).toBe(true);
    expect(result.expected).toBe('2');
  });

  it('数值等价：2 / 2.0 / 带空格 都算对', () => {
    for (const response of ['2', '2.0', ' 2 ', '+2']) {
      expect(judgeAnswer({ value: 2 }, response).correct, response).toBe(true);
    }
  });

  it('大小写与全角空格归一化', () => {
    expect(judgeAnswer({ value: 'A' }, ' a ').correct).toBe(true);
    expect(judgeAnswer({ value: 'x=1' }, 'X=1').correct).toBe(true);
  });

  it('空作答 → 判为错（expected 只留在内部，页面提交前不渲染）', () => {
    const result = judgeAnswer({ value: '2' }, '   ');
    expect(result.gradable).toBe(true);
    expect(result.correct).toBe(false);
    expect(result.expected).toBe('2');
  });

  it('多值答案用 " / " 连接', () => {
    const result = judgeAnswer({ values: ['A', 'B'] }, 'C');
    expect(result.correct).toBe(false);
    expect(result.expected).toBe('A / B');
  });

  it('带 rubric 的题不做字符串比对，交给自评', () => {
    const result = judgeAnswer({ value: 'x=1', rubric: ['写出换元', '算出 x=1'] }, 'x=1');
    expect(result.gradable).toBe(false);
    expect(result.expected).toBeNull();
  });

  it('有主字段时不用 text 兜底（解析文本不能当成答案）', () => {
    const result = judgeAnswer({ value: '2', text: '因为 2+2=4，所以答案是 2' }, '2');
    expect(result.correct).toBe(true);
    expect(result.expected).toBe('2');
  });
});