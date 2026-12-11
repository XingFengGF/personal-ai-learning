import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../kernel/api/client', () => ({
  api: { get: vi.fn(), post: vi.fn() },
}));

import { api } from '../../kernel/api/client';
import {
  getPracticeQuestion,
  listPracticeQuestions,
  listQuestionsForKnowledgePoint,
  submitGradedAttempt,
} from './api';

const get = vi.mocked(api.get);
const post = vi.mocked(api.post);

beforeEach(() => {
  get.mockReset();
  post.mockReset();
});

describe('练习页取题：一律要求学生视图', () => {
  it('列表 / 详情 / 按知识点选题都带 view=student', async () => {
    get.mockResolvedValue({} as never);

    await listPracticeQuestions(3);
    expect(get).toHaveBeenNthCalledWith(1, '/questions/', {
      query: { limit: 3, offset: 0, view: 'student' },
    });

    await getPracticeQuestion('11111111-1111-4111-8111-111111111111');
    expect(get).toHaveBeenNthCalledWith(
      2,
      '/questions/11111111-1111-4111-8111-111111111111',
      { query: { view: 'student' } },
    );

    await listQuestionsForKnowledgePoint('55555555-5555-4555-8555-555555555555', 1);
    expect(get).toHaveBeenNthCalledWith(3, '/questions/', {
      query: {
        knowledge_point_id: '55555555-5555-4555-8555-555555555555',
        limit: 1,
        offset: 0,
        view: 'student',
      },
    });
  });
});

describe('submitGradedAttempt：POST /attempts 交作答原文，不交 is_correct', () => {
  it('body 含 submitted_answer / self_report，且没有 is_correct', async () => {
    post.mockResolvedValue({} as never);
    const payload = {
      question_id: '11111111-1111-4111-8111-111111111111',
      question_version: 2,
      evidence_type: 'E1' as const,
      hint_level_used: 'L0' as const,
      client_attempt_id: '22222222-2222-4222-8222-222222222222',
      submitted_answer: '2',
      self_report: false,
    };

    await submitGradedAttempt(payload);

    expect(post).toHaveBeenCalledWith('/attempts', payload);
    const body = post.mock.calls[0]?.[1] as Record<string, unknown>;
    expect(body.submitted_answer).toBe('2');
    expect(body.self_report).toBe(false);
    expect('is_correct' in body).toBe(false);
  });
});