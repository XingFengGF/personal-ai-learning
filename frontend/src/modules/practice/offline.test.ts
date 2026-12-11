import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./api', () => ({
  submitAttempt: vi.fn(),
  submitGradedAttempt: vi.fn(),
}));

import { submitAttempt, submitGradedAttempt } from './api';
import { isAttemptAnswer, isGradedPayload, submitAttemptCompat } from './offline';
import { buildGradedPayload } from './submission';

const GRADED = buildGradedPayload({
  questionId: '11111111-1111-4111-8111-111111111111',
  questionVersion: 2,
  evidenceType: 'E1',
  hintLevelUsed: 'L0',
  clientAttemptId: '22222222-2222-4222-8222-222222222222',
  submittedAnswer: '2',
  selfReport: false,
  viewedSolutionBeforeAnswer: false,
  durationMs: 12_000,
  expectedDurationMs: 60_000,
  errorType: '',
  retestOf: null,
});

beforeEach(() => {
  vi.mocked(submitAttempt).mockReset();
  vi.mocked(submitGradedAttempt).mockReset();
});

describe('离线重放：同一 payload 仍走服务端判分路径', () => {
  it('graded payload 调 submitGradedAttempt，不调旧 submitAttempt', async () => {
    vi.mocked(submitGradedAttempt).mockResolvedValue({
      status: 'recorded',
      is_correct: true,
    } as never);

    const result = await submitAttemptCompat(GRADED);

    expect(isGradedPayload(GRADED)).toBe(true);
    expect(submitGradedAttempt).toHaveBeenCalledWith(GRADED);
    expect(submitAttempt).not.toHaveBeenCalled();
    expect(isAttemptAnswer(result)).toBe(true);
  });

  it('旧 payload（带 is_correct）仍走 submitAttempt，不被新分支吞掉', async () => {
    const legacy = {
      question_id: '11111111-1111-4111-8111-111111111111',
      question_version: 2,
      evidence_type: 'E1' as const,
      hint_level_used: 'L0' as const,
      client_attempt_id: '33333333-3333-4333-8333-333333333333',
      is_correct: true,
      expected_duration_ms: 60_000,
    };
    vi.mocked(submitAttempt).mockResolvedValue({ attempt_id: 'legacy' } as never);

    const result = await submitAttemptCompat(legacy);

    expect(isGradedPayload(legacy)).toBe(false);
    expect(submitAttempt).toHaveBeenCalledWith(legacy);
    expect(submitGradedAttempt).not.toHaveBeenCalled();
    expect(isAttemptAnswer(result)).toBe(false);
  });
});