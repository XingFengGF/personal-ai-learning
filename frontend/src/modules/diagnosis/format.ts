/** 诊断模块的展示层文案与格式化（后端只给代码/浮点数，中文口径在这里统一）。 */
import type { ApiError } from '../../kernel/api/client';

import type { DiagnosisLevel, DiagnosisSessionStatus } from './api';

/**
 * toast 文案：``ApiError.displayMessage`` 对非 0 状态已带 ``（code）``，422 还带字段明细；
 * 只有网络层（``status === 0``）不带 code，这里补一次，保证「错误 toast 一定带 code」。
 */
export function errorMessage(error: ApiError): string {
  if (error.status === 0 && error.code) {
    return `${error.displayMessage}（${error.code}）`;
  }
  return error.displayMessage;
}

/** 停诊原因：与后端 ``stop_rules.STOP_*`` 一一对应，未识别的原样显示。 */
const STOP_REASON_LABELS: Record<string, string> = {
  user_stopped: '你手动停止了诊断',
  question_budget_exhausted: '题量预算已用尽',
  credible_interval_narrow: '可信区间已足够窄，提前收束',
  prediction_streak: '连续预测命中，提前收束',
  duration_exceeded: '达到时长上限',
};

export function stopReasonLabel(reason: string | null | undefined): string {
  if (!reason) return '未记录停诊原因';
  return STOP_REASON_LABELS[reason] ?? reason;
}

export function sessionStatusLabel(status: DiagnosisSessionStatus): string {
  if (status === 'active') return '进行中';
  if (status === 'stopped') return '已结束';
  return status;
}

export interface LevelMeta {
  label: string;
  tone: 'emerald' | 'amber' | 'slate';
  hint: string;
}

/**
 * 三档结论。后端 ``verdict_level`` 明确「只给大概率会 / 大概率不会 / 说不准，
 * 不给百分比」，所以这里也只做粗分类展示。
 */
const LEVEL_META: Record<string, LevelMeta> = {
  likely_mastered: {
    label: '大概率会',
    tone: 'emerald',
    hint: '这一档知识点当前更像已掌握。',
  },
  likely_unmastered: {
    label: '大概率不会',
    tone: 'amber',
    hint: '这一档知识点当前更像还没掌握，建议优先补。',
  },
  unsure: {
    label: '说不准',
    tone: 'slate',
    hint: '证据还不足以判断，继续练几题会更稳。',
  },
};

export function levelMeta(level: DiagnosisLevel): LevelMeta {
  return (
    LEVEL_META[level] ?? {
      label: level,
      tone: 'slate',
      hint: '后端返回了前端未收录的结论档位。',
    }
  );
}

/** 题量预算的展示兜底：后端默认 20，异常值也不至于显示 ``undefined``。 */
export function budgetOf(value: number | null | undefined): number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : 20;
}

/** ``n / 20`` + 百分比（进度条用）。 */
export function progressOf(asked: number, budget: number): number {
  if (!Number.isFinite(asked) || !Number.isFinite(budget) || budget <= 0) return 0;
  return Math.min(100, Math.max(0, (asked / budget) * 100));
}

/** 题目难度（``difficulty`` 是 0..1 的浮点，可能为 null）。 */
export function difficultyLabel(value: number | null): string | null {
  if (value === null || !Number.isFinite(value)) return null;
  if (value >= 0.8) return '偏难';
  if (value >= 0.6) return '中等偏难';
  if (value >= 0.4) return '中等';
  if (value >= 0.2) return '偏易';
  return '很基础';
}

export function questionTypeLabel(type: string): string {
  const map: Record<string, string> = {
    single_choice: '单选',
    multiple_choice: '多选',
    fill_blank: '填空',
    short_answer: '简答',
    calculation: '计算',
    proof: '证明',
    true_false: '判断',
  };
  return map[type] ?? type;
}

/** 结果里的 ``is_provisional`` / ``unstable`` 只是副标记，给短文案即可。 */
export function qualityTags(entry: {
  is_provisional: boolean;
  unstable: boolean;
}): string[] {
  const tags: string[] = [];
  if (entry.is_provisional) tags.push('暂定');
  if (entry.unstable) tags.push('不稳定');
  return tags;
}

/**
 * 后验区间半宽的粗粒度描述。
 *
 * 后端说得很清楚：三档结论不对外解释成百分比，所以这里只给「证据够不够」，
 * 不把 ``mastery_estimate`` / ``uncertainty`` 的原始浮点贴到界面上。
 */
export function uncertaintyLabel(uncertainty: number): string {
  if (!Number.isFinite(uncertainty)) return '证据情况未知';
  if (uncertainty <= 0.1) return '证据较充分';
  if (uncertainty <= 0.25) return '证据一般';
  return '证据偏少';
}

/** 把 ISO 时间转成本地 ``YYYY-MM-DD HH:mm``；解析失败时原样返回。 */
export function formatDateTime(raw: string | null | undefined): string {
  if (!raw) return '—';
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  const pad = (value: number): string => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}