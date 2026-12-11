/**
 * tutor 模块的展示层文案与纯函数（严格对齐后端契约，不虚构状态）。
 *
 * 后端来源：
 * - 等级 / 策略 / 解析可见性：``modules/tutor/contracts.py``、``ladder.py``；
 * - 三条「无进展」判据：``modules/tutor/progress.py``；
 * - 错误码：``service.py``（``solution_not_available`` 等）。
 */
import type { ApiError } from '../../kernel/api/client';

// ------------------------------------------------------------------- 等级

export interface HintLevelMeta {
  value: string;
  label: string;
  hint: string;
}

/** L0–L4 与 ``ladder.py`` 的行为表一一对应。 */
export const HINT_LEVELS: readonly HintLevelMeta[] = [
  { value: 'L0', label: 'L0 · 观察', hint: '只记录思路，不打断、不给提示（不调用模型）' },
  { value: 'L1', label: 'L1 · 轻提示', hint: '点出入口，不给核心步骤' },
  { value: 'L2', label: 'L2 · 分步引导', hint: '逐步引导；此后作答按 E3 计' },
  { value: 'L3', label: 'L3 · 针对性讲解', hint: '带范例讲解；强制 E3' },
  { value: 'L4', label: 'L4 · 完整答案视图', hint: '仅显式请求、单次有效且 space 开放；强制 E3' },
];

const LEVEL_BY_VALUE = new Map(HINT_LEVELS.map((item) => [item.value, item]));

export function hintLevelLabel(level: string | null | undefined): string {
  if (!level) return '—';
  return LEVEL_BY_VALUE.get(level)?.label ?? level;
}

export function hintLevelHint(level: string | null | undefined): string {
  if (!level) return '';
  return LEVEL_BY_VALUE.get(level)?.hint ?? '';
}

export function hintLevelIndex(level: string | null | undefined): number {
  const index = HINT_LEVELS.findIndex((item) => item.value === level);
  return index < 0 ? 0 : index;
}

/** 等级徽标配色：等级越高越「靠近答案」，用色也越热。 */
export function hintLevelTone(level: string): string {
  switch (level) {
    case 'L0':
      return 'slate';
    case 'L1':
      return 'sky';
    case 'L2':
      return 'violet';
    case 'L3':
      return 'amber';
    case 'L4':
      return 'amber';
    default:
      return 'outline';
  }
}

// --------------------------------------------------------------- 回复来源

const REPLY_SOURCE_META: Record<string, { label: string; tone: string; hint: string }> = {
  rule: {
    label: '规则回复',
    tone: 'sky',
    hint: '确定性回复（L0 引导语 / L4 通知），不消耗模型调用',
  },
  llm: {
    label: '模型回复',
    tone: 'emerald',
    hint: '由 space 配置的模型生成',
  },
  degraded: {
    label: '降级回复',
    tone: 'amber',
    hint: '模型不可用或超预算，后端返回固定失败兜底文案，不会伪造答案',
  },
};

export function replySourceMeta(source: string): { label: string; tone: string; hint: string } {
  return (
    REPLY_SOURCE_META[source] ?? {
      label: source,
      tone: 'outline',
      hint: '未知来源（后端新增取值）',
    }
  );
}

// --------------------------------------------------------------- 策略/状态

const POLICY_LABELS: Record<string, string> = {
  capped_L1: 'L1 封顶（对照臂）',
  adaptive_L0L3: '自适应 L0–L3',
};

export function policyLabel(policy: string): string {
  return POLICY_LABELS[policy] ?? policy;
}

const SOLUTION_VIEW_LABELS: Record<string, string> = {
  on_request: '随时可查看解析',
  after_attempt: '提交作答后可查看解析',
  after_hint_ladder: '完成提示阶梯（≥L2）后可查看解析',
};

export function solutionViewLabel(view: string): string {
  return SOLUTION_VIEW_LABELS[view] ?? view;
}

const STATUS_LABELS: Record<string, string> = {
  active: '进行中',
  closed: '已结束',
};

export function sessionStatusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

// ---------------------------------------------------------- 无进展三判据

export interface ProgressReasonMeta {
  value: string;
  label: string;
  hint: string;
}

/** 三条判据来自 ``progress.py``；任意命中即本轮「无进展」。 */
export const PROGRESS_REASONS: readonly ProgressReasonMeta[] = [
  {
    value: 'same_error_twice',
    label: '同一错误类型连续出现',
    hint: '相邻两轮都提交了相同的 error_type（分类由后端落库，不做文本猜测）',
  },
  {
    value: 'no_new_steps',
    label: '没有新增有效步骤',
    hint: '相邻两轮的 step_records 按稳定 step 标识比较后没有新增',
  },
  {
    value: 'over_time',
    label: '用时超过预估',
    hint: '本轮未提交，且用时 > 2 × 预估用时（time_ratio 可被 space 配置覆盖）',
  },
];

export function progressReasonLabel(reason: string | null | undefined): string {
  if (!reason) return '—';
  return PROGRESS_REASONS.find((item) => item.value === reason)?.label ?? reason;
}

// -------------------------------------------------------------- 证据类型

const EVIDENCE_LABELS: Record<string, string> = {
  E1: '独立作答',
  E2: '轻提示后',
  E3: '讲解/看解析后',
  E4: '延迟复测',
  E5: '变式/迁移',
  E6: '项目/实践',
};

export function evidenceLabel(code: string): string {
  return EVIDENCE_LABELS[code] ?? code;
}

// ------------------------------------------------------------------ 错误

/** 安全读取 ``ApiError.details`` 里的字符串字段。 */
export function readDetail(details: unknown, key: string): string | null {
  if (typeof details !== 'object' || details === null || Array.isArray(details)) return null;
  const value = (details as Record<string, unknown>)[key];
  return typeof value === 'string' && value.trim() ? value : null;
}

export interface ErrorCopy {
  title: string;
  hint: string;
  retryable: boolean;
}

/**
 * 把 tutor 常见错误码翻译成可操作文案。
 *
 * 401 由 ``kernel/api/client`` 全局处理（刷新 / 跳登录），这里不重复。
 */
export function describeTutorError(error: ApiError | null): ErrorCopy {
  if (error === null) {
    return { title: '加载失败', hint: '请稍后重试。', retryable: true };
  }
  switch (error.code) {
    case 'tutor_session_not_found':
      return {
        title: '导师会话不存在',
        hint: '该会话不在当前 space / 账号下，或已被清理。回上一页重新创建会话即可。',
        retryable: false,
      };
    case 'question_not_found':
      return {
        title: '题目不存在或不可见',
        hint: '该题不在当前 space / 学段可见范围内；换一道题，或改用「自由提问」。',
        retryable: false,
      };
    case 'session_closed':
      return {
        title: '该会话已结束',
        hint: '已关闭的会话不能再发送回合；请回到选题页新建一个会话。',
        retryable: false,
      };
    case 'hint_level_not_allowed':
      return {
        title: '当前条件不允许升级',
        hint: '可能受 space 的 max_hint_level 或 policy（L1 封顶）限制；可在进度面板确认当前等级。',
        retryable: false,
      };
    case 'l4_not_enabled_for_space':
      return {
        title: '该 space 未开放 L4',
        hint: 'L4（完整答案视图）需要 space 配置 max_hint_level >= 4。',
        retryable: false,
      };
    case 'l4_already_used':
      return {
        title: 'L4 本会话已用过',
        hint: 'L4 单次有效，不能再请求第二次。',
        retryable: false,
      };
    case 'invalid_hint_level':
      return {
        title: '目标等级不合法',
        hint: 'target_level 只能是 L1–L4。',
        retryable: false,
      };
    case 'question_unavailable':
      return {
        title: '题库暂时不可用',
        hint: '这次没有读到题目（可能是题库服务抖动），本次不计入「看过答案」；稍后重试即可。',
        retryable: true,
      };
    case 'solution_unavailable':
      return {
        title: '这道题暂时没有可查看的解析',
        hint: '无题会话或题库没有录入解析时，系统不会记成「看过答案」；可以继续用对话求助。',
        retryable: false,
      };
    case 'solution_not_available':
      return {
        title: '当前策略下还不能查看解析',
        hint: buildSolutionBlockHint(error),
        retryable: false,
      };
    case 'validation_failed':
      return {
        title: '请求参数不合法',
        hint: error.detailMessage ?? '请检查输入（例如 message 长度 1–8000、自述 1–4000 字）。',
        retryable: false,
      };
    default:
      return {
        title: '请求失败',
        hint:
          error.status === 0
            ? '后端可能未启动或网络中断；确认服务可用后重试。'
            : '可重试一次；若持续失败，请查看后端日志与 request_id。',
        retryable: true,
      };
  }
}

/** 403 ``solution_not_available`` 的 details.reason → 一句人话。 */
export function solutionBlockReasonLabel(reason: string | null): string {
  switch (reason) {
    case 'attempt_required':
      return '当前策略是 after_attempt：要先提交一次作答才开放解析。';
    case 'hint_ladder_not_completed':
      return '当前策略是 after_hint_ladder：需要先走完提示阶梯（最高用到 L2 及以上）。';
    case 'unknown_policy_requires_attempt':
      return 'space 的 solution_view 配置无法识别，后端按最保守策略要求先提交作答。';
    case 'already_viewed':
      return '本次会话已查看过解析。';
    default:
      return '先按当前策略完成前置条件（提交作答或走完提示阶梯）后再来看解析。';
  }
}

function buildSolutionBlockHint(error: ApiError): string {
  const reason = readDetail(error.details, 'reason');
  const view = readDetail(error.details, 'solution_view');
  const prefix = view ? `当前 space 的解析策略：${solutionViewLabel(view)}。` : '';
  return `${prefix}${solutionBlockReasonLabel(reason)}`;
}

// -------------------------------------------------------------- 小工具

/** 题干可能多行，列表里只显示一行预览。 */
export function stemPreview(stem: string, maxLength = 88): string {
  const singleLine = stem.replace(/\s+/g, ' ').trim();
  if (singleLine.length <= maxLength) return singleLine;
  return `${singleLine.slice(0, maxLength)}…`;
}

/** ISO 时间 → ``HH:mm``（不引入日期库；无法解析时原样返回）。 */
export function formatClock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const hours = String(date.getHours()).padStart(2, '0');
  const minutes = String(date.getMinutes()).padStart(2, '0');
  return `${hours}:${minutes}`;
}