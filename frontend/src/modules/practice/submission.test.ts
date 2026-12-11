import { describe, expect, it } from 'vitest';

import {
  buildAttemptPayload,
  buildGradedPayload,
  isAnswerScrubbed,
  RETEST_DEGRADED_MARKER,
  retestPlan,
} from './submission';

const BASE = {
  questionId: '11111111-1111-4111-8111-111111111111',
  questionVersion: 3,
  evidenceType: 'E1' as const,
  hintLevelUsed: 'L0' as const,
  clientAttemptId: '22222222-2222-4222-8222-222222222222',
  isCorrect: true,
  viewedSolutionBeforeAnswer: false,
  durationMs: 12_000,
  expectedDurationMs: 60_000,
  errorType: '',
  retestOf: null,
};

describe('buildAttemptPayload：复测必须挂 parent 并降权', () => {
  it('首次作答：不带 is_retest / parent / step_records', () => {
    const payload = buildAttemptPayload(BASE);
    expect(payload.is_retest).toBeUndefined();
    expect(payload.parent_attempt_id).toBeUndefined();
    expect(payload.step_records).toBeUndefined();
  });

  it('同题复测：is_retest=true + parent_attempt_id + retest_degraded 标记', () => {
    const payload = buildAttemptPayload({
      ...BASE,
      retestOf: '33333333-3333-4333-8333-333333333333',
    });
    expect(payload.is_retest).toBe(true);
    expect(payload.parent_attempt_id).toBe('33333333-3333-4333-8333-333333333333');
    // 后端见到这个标记才会把 weight_source 写成 degraded（attempts/service.py:97-127）。
    expect(payload.step_records).toEqual({ [RETEST_DEGRADED_MARKER]: true });
  });

  it('复测时「看过解析」标记原样保留，不会被洗成 false', () => {
    const payload = buildAttemptPayload({
      ...BASE,
      retestOf: '33333333-3333-4333-8333-333333333333',
      viewedSolutionBeforeAnswer: true,
    });
    expect(payload.viewed_solution_before_answer).toBe(true);
  });
});

describe('buildAttemptPayload：error_type 只允许在答错时出现', () => {
  it('答对 + 填了错误类型 → 不带 error_type（否则它就是答对预言机）', () => {
    const payload = buildAttemptPayload({ ...BASE, isCorrect: true, errorType: '符号错误' });
    expect('error_type' in payload).toBe(false);
  });

  it('答错 + 填了错误类型 → 带上（去空格）', () => {
    const payload = buildAttemptPayload({
      ...BASE,
      isCorrect: false,
      errorType: '  符号错误  ',
    });
    expect(payload.error_type).toBe('符号错误');
  });

  it('答错但没填 → 不带空字符串字段', () => {
    const payload = buildAttemptPayload({ ...BASE, isCorrect: false, errorType: '   ' });
    expect('error_type' in payload).toBe(false);
  });
});

describe('retestPlan：只有拿到服务端 id 才进入复测态', () => {
  it('入账成功 → parent 指向该 attempt，且武装（下一次提交才算复测）', () => {
    expect(retestPlan('44444444-4444-4444-8444-444444444444')).toEqual({
      parent: '44444444-4444-4444-8444-444444444444',
      armed: true,
    });
  });

  it('只有离线记录（没有服务端 id）→ 不武装、无 parent，绝不伪造复测', () => {
    // 后端 `is_retest=True` 时 parent 必填（attempts/evidence.py:101），伪造会 422。
    expect(retestPlan(null)).toEqual({ parent: null, armed: false });
  });
});

const GRADED_BASE = {
  questionId: '11111111-1111-4111-8111-111111111111',
  questionVersion: 3,
  evidenceType: 'E1' as const,
  hintLevelUsed: 'L0' as const,
  clientAttemptId: '22222222-2222-4222-8222-222222222222',
  submittedAnswer: '2',
  selfReport: false,
  viewedSolutionBeforeAnswer: false,
  durationMs: 12_000,
  expectedDurationMs: 60_000,
  errorType: '',
  retestOf: null,
};

describe('isAnswerScrubbed：区分学生视图与旧后端', () => {
  it('answer 为空对象 / 空串 / 空数组 / 缺失 → 已脱敏，判分交给服务端', () => {
    expect(isAnswerScrubbed({})).toBe(true);
    expect(isAnswerScrubbed('')).toBe(true);
    expect(isAnswerScrubbed([])).toBe(true);
    expect(isAnswerScrubbed(null)).toBe(true);
    expect(isAnswerScrubbed(undefined)).toBe(true);
  });

  it('answer 仍有内容 → 旧后端未脱敏，继续走本地判分旧路径', () => {
    expect(isAnswerScrubbed({ value: '2' })).toBe(false);
    const payload = buildAttemptPayload(BASE);
    expect(payload.is_correct).toBe(true);
  });
});

describe('buildGradedPayload：服务端判分不由前端给 is_correct', () => {
  it('学生视图提交体含 submitted_answer，且不含 is_correct', () => {
    const payload = buildGradedPayload(GRADED_BASE);
    expect(payload.submitted_answer).toBe('2');
    expect(payload.self_report).toBe(false);
    expect('is_correct' in payload).toBe(false);
  });

  it('自评答对 → self_report=true（后端只写低权重 E3，不当作独立证据）', () => {
    const payload = buildGradedPayload({ ...GRADED_BASE, selfReport: true });
    expect(payload.self_report).toBe(true);
    expect('is_correct' in payload).toBe(false);
  });

  it('复测继续挂 parent + retest_degraded，降权口径不因判分方变化而丢', () => {
    const payload = buildGradedPayload({
      ...GRADED_BASE,
      retestOf: '33333333-3333-4333-8333-333333333333',
    });
    expect(payload.is_retest).toBe(true);
    expect(payload.parent_attempt_id).toBe('33333333-3333-4333-8333-333333333333');
    expect(payload.step_records).toEqual({ [RETEST_DEGRADED_MARKER]: true });
  });
});