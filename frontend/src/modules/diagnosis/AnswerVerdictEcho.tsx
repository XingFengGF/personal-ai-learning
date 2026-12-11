/**
 * 诊断作答后的判分回显。
 *
 * 单独成文件是为了可测：这段文案是 B2 的诚实性要求所在——诊断的对/错是**用户自评**
 * 上报、后端原样接收（``diagnosis/api.py:194``），页面不能写成「系统判定：答对」；
 * 能确定的事情只有「按 E1 入账」。
 */
import type { ReactElement } from 'react';

export interface AnswerVerdictEchoProps {
  /** ``null`` = 还没答过题，什么都不渲染。 */
  verdict: { correct: boolean } | null;
}

export interface SessionScopedVerdict {
  sessionId: string;
  correct: boolean;
}

/**
 * 判分回显的**会话归属**判定。
 *
 * ``/diagnosis/A`` → ``/diagnosis/B`` 走同一条路由、同一个组件实例（没有 ``key``），
 * 早先用 ``useEffect(() => setLastVerdict(null), [sessionId])`` 清零，但 effect 在
 * paint 之后才跑，切会话会先闪一帧「上一题：你自评答对」。改成把 sessionId 存进状态、
 * 渲染时比对：对不上就当没答过。
 *
 * 抽成纯函数是为了能被单测锁住——组件级 SSR 测不到「切会话」，而这正是 bug 现场。
 */
export function verdictForSession(
  stored: SessionScopedVerdict | null,
  sessionId: string,
): { correct: boolean } | null {
  if (stored === null || stored.sessionId !== sessionId) return null;
  return { correct: stored.correct };
}

export function AnswerVerdictEcho({ verdict }: AnswerVerdictEchoProps): ReactElement | null {
  if (verdict === null) return null;
  return (
    <p
      className={`dx-answer-echo${verdict.correct ? ' dx-answer-echo--ok' : ' dx-answer-echo--bad'}`}
      role="status"
    >
      上一题已记录：<strong>你自评{verdict.correct ? '答对' : '答错'}</strong> · 诊断作答按{' '}
      <code>E1</code>（独立作答、无提示）入账，与练习页的六档证据分类同一套口径。
    </p>
  );
}