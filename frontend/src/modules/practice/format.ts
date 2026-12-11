/**
 * 结果卡上的耗时格式化。
 *
 * 单独成函数是因为这里踩过一次「NaN 秒」：早先写的是
 * ``attempt.duration_ms === null ? '—' : Math.round(attempt.duration_ms / 1000)``，
 * 而 ``duration_ms`` 在旧后端/旧 fixture 里可能**整个字段缺省**（``undefined``），
 * 于是渲染出「NaN 秒」。用 ``typeof === 'number'`` 判断，缺失与脏值统一显示「—」。
 */
export function formatDurationMs(durationMs: unknown): string {
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0) {
    return '—';
  }
  return `${Math.round(durationMs / 1000)} 秒`;
}