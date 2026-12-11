/**
 * 诊断会话页的首帧冒烟测试：进度条、出题中状态、以及「还没作答就没有回显」。
 *
 * 只覆盖首帧（SSR 不跑 effect，所以拿不到下一题），但足以锁住三件事：
 * 面板块不崩、进度数字来自会话投影、以及回显不会在没作答时冒出来。
 */
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import DiagnosisSessionPage from './DiagnosisSessionPage';

const h = vi.hoisted(() => {
  const noop = (): void => undefined;
  const SESSION_ID = '11111111-1111-4111-8111-111111111111';
  const SESSION = {
    session_id: SESSION_ID,
    status: 'active',
    asked_count: 3,
    question_budget: 10,
    started_at: '2026-12-08T12:00:00Z',
    stop_reason: null,
    uncertainty: 0.4,
  };
  return { noop, SESSION_ID, SESSION };
});

vi.mock('react-router-dom', () => ({
  useParams: () => ({ sessionId: h.SESSION_ID }),
  useNavigate: () => h.noop,
  Link: ({ to, children }: { to: string; children?: unknown }) => (
    <a href={to}>{children as never}</a>
  ),
}));

vi.mock('../../kernel/hooks/useAsyncData', () => ({
  useAsyncData: () => ({ data: h.SESSION, loading: false, error: null, reload: h.noop }),
}));

vi.mock('../../kernel/hooks/useKnowledgeNames', () => ({
  useKnowledgeNames: () => ({ names: new Map<string, string>(), loading: false }),
  knowledgeLabel: (_names: unknown, id: string) => `知识点 ${id.slice(0, 4)}`,
}));

vi.mock('../../kernel/ui/Toast', () => ({
  useToast: () => ({ success: h.noop, error: h.noop, info: h.noop, warning: h.noop }),
}));

vi.mock('./storage', () => ({ rememberLastSessionId: h.noop }));

vi.mock('./api', () => ({
  getDiagnosisSession: vi.fn(async () => h.SESSION),
  getNextQuestion: vi.fn(async () => null),
  answerQuestion: vi.fn(),
  getDiagnosisVerdict: vi.fn(),
  createDiagnosisSession: vi.fn(),
  stopDiagnosisSession: vi.fn(),
  asApiError: (error: unknown) => error,
}));

describe('DiagnosisSessionPage：首帧', () => {
  const html = renderToStaticMarkup(<DiagnosisSessionPage />);

  it('进度取自会话投影（3 / 10），不是写死的', () => {
    expect(html).toContain('<strong>3</strong> / 10 题');
    expect(html).toContain('已完成 3 / 10 题');
  });

  it('题目还没拉到 → 显示「正在出题…」，而不是空卡片', () => {
    expect(html).toContain('正在出题…');
  });

  it('没作答过就没有判分回显（回显只属于提交之后）', () => {
    expect(html).not.toContain('上一题已记录');
    expect(html).not.toContain('你自评');
  });
});