/**
 * 诊断作答回显：文案必须写明「你自评」，并说明按 E1 入账。
 *
 * 这条是 B2 的诚实性红线之一：诊断的答对/答错来自用户自评上报
 * （``diagnosis/api.py:194`` 原样接收 ``is_correct``），后端不做判题；
 * 写成「判定：答对」就是把自评冒充满分判分。
 */
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { AnswerVerdictEcho, verdictForSession } from './AnswerVerdictEcho';

function render(verdict: { correct: boolean } | null): string {
  return renderToStaticMarkup(<AnswerVerdictEcho verdict={verdict} />);
}

describe('AnswerVerdictEcho：自评 + E1 口径', () => {
  it('还没作答 → 什么都不渲染', () => {
    expect(render(null)).toBe('');
  });

  it('自评答对 → 「你自评答对」，并写明按 E1 入账', () => {
    const html = render({ correct: true });
    expect(html).toContain('上一题已记录');
    expect(html).toContain('你自评答对');
    expect(html).toContain('<code>E1</code>');
    expect(html).toContain('独立作答、无提示');
  });

  it('自评答错 → 「你自评答错」', () => {
    const html = render({ correct: false });
    expect(html).toContain('你自评答错');
  });

  it('不把它写成「系统判定」，也不用会让人误以为是判题的对错徽章', () => {
    const html = render({ correct: true });
    expect(html).not.toContain('判定：答对');
    expect(html).not.toContain('系统判定');
  });
});

describe('verdictForSession：回显必须属于当前会话', () => {
  it('同会话 → 照旧回显', () => {
    expect(verdictForSession({ sessionId: 'A', correct: false }, 'A')).toEqual({ correct: false });
  });

  it('切到别的会话 → null（这是切会话闪旧判分的 bug 现场）', () => {
    // 早先用 effect 清空，paint 之后才跑，A→B 首帧会显示 A 的「你自评答对」。
    expect(verdictForSession({ sessionId: 'A', correct: true }, 'B')).toBeNull();
  });

  it('还没答过 → null', () => {
    expect(verdictForSession(null, 'A')).toBeNull();
  });
});