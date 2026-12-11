/**
 * 结果卡耗时格式化：这里踩过「NaN 秒」——`duration_ms` 缺省（undefined）时
 * 早先的 `=== null` 判断放行，`Math.round(undefined / 1000)` 直接渲染成 NaN。
 */
import { describe, expect, it } from 'vitest';

import { formatDurationMs } from './format';

describe('formatDurationMs：缺失/脏值只能是「—」，绝不能是 NaN', () => {
  it('正常毫秒 → 四舍五入到秒', () => {
    expect(formatDurationMs(0)).toBe('0 秒');
    expect(formatDurationMs(1499)).toBe('1 秒');
    expect(formatDurationMs(60_000)).toBe('60 秒');
  });

  it('字段缺省（undefined）→ 「—」而不是「NaN 秒」', () => {
    expect(formatDurationMs(undefined)).toBe('—');
  });

  it('null → 「—」', () => {
    expect(formatDurationMs(null)).toBe('—');
  });

  it('非数字/NaN/Infinity/负数 → 「—」', () => {
    expect(formatDurationMs('1200')).toBe('—');
    expect(formatDurationMs(Number.NaN)).toBe('—');
    expect(formatDurationMs(Number.POSITIVE_INFINITY)).toBe('—');
    expect(formatDurationMs(-1)).toBe('—');
  });
});