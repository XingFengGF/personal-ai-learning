/** admin 模块的展示辅助：时间、短 id、枚举中文标签与徽章色调。 */
import type { Contribution } from './api';

const pad = (value: number): string => String(value).padStart(2, '0');

/** ISO 时间 → 本地 `YYYY-MM-DD HH:mm`；无法解析时原样返回。 */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** UUID 太长，列表里只露出前 8 位；完整值放 title 提示。 */
export function shortId(value: string | null | undefined, length = 8): string {
  if (!value) return '—';
  return value.length <= length ? value : value.slice(0, length);
}

/** 徽章色调，取值对应 index.css 里的 ``badge--<tone>``。 */
export type BadgeTone = 'slate' | 'amber' | 'sky' | 'emerald' | 'violet' | 'outline';

const PLATFORM_ROLE_LABELS: Record<string, string> = {
  admin: '平台管理员',
  user: '普通用户',
  dev: '开发者',
};

export function platformRoleLabel(role: string | null | undefined): string {
  if (!role) return '未知';
  return PLATFORM_ROLE_LABELS[role] ?? role;
}

const SPACE_ROLE_LABELS: Record<string, string> = {
  owner: '所有者',
  teacher: '教师',
  student: '学生',
  admin: '空间管理员',
  member: '成员',
};

export function spaceRoleLabel(role: string | null | undefined): string {
  if (!role) return '未知';
  return SPACE_ROLE_LABELS[role] ?? role;
}

const SPACE_KIND_LABELS: Record<string, string> = {
  individual: '个人',
  class: '班级',
  mixed: '混合',
};

export function spaceKindLabel(kind: string | null | undefined): string {
  if (!kind) return '未知';
  return SPACE_KIND_LABELS[kind] ?? kind;
}

const CONTRIBUTION_STATUS_LABELS: Record<string, string> = {
  pending: '待审核',
  approved: '已通过',
  rejected: '已拒绝',
};

export function contributionStatusLabel(status: string): string {
  return CONTRIBUTION_STATUS_LABELS[status] ?? status;
}

export function contributionStatusTone(status: string): BadgeTone {
  if (status === 'approved') return 'emerald';
  if (status === 'rejected') return 'slate';
  return 'amber';
}

const CONFIRMATION_KIND_LABELS: Record<string, string> = {
  question_fix: '题目修正',
  plan_change: '计划调整',
  other: '其他',
};

export function confirmationKindLabel(kind: string): string {
  return CONFIRMATION_KIND_LABELS[kind] ?? kind;
}

const CONFIRMATION_STATUS_LABELS: Record<string, string> = {
  pending: '待确认',
  accepted: '已接受',
  rejected: '已拒绝',
  expired: '已过期',
};

export function confirmationStatusLabel(status: string): string {
  return CONFIRMATION_STATUS_LABELS[status] ?? status;
}

/**
 * 贡献列表的主摘要。
 *
 * 后端 `ContributionOut` **不含题干**：审核接口只回传来源题 id，而来源题是贡献者
 * 的 personal 题，管理员也没有读权限（后端 `_visibility` 只放行本人）。所以这里按
 * 可用信息降级：``ai_preprocess.stem_preview``（后端若补字段即生效）→ 提交说明 →
 * 来源题短 id。
 */
export function contributionPreview(contribution: Contribution): string {
  const preview = contribution.ai_preprocess?.stem_preview;
  if (typeof preview === 'string' && preview.trim()) return preview.trim();
  const note = contribution.submit_note?.trim();
  if (note) return note;
  return `来源题 ${shortId(contribution.source_question_id)}（接口未回传题干）`;
}

/** 摘要当前用的是题干还是提交说明，用于给用户一个小标签。 */
export function contributionPreviewSource(contribution: Contribution): 'stem' | 'note' | 'none' {
  const preview = contribution.ai_preprocess?.stem_preview;
  if (typeof preview === 'string' && preview.trim()) return 'stem';
  if (contribution.submit_note?.trim()) return 'note';
  return 'none';
}

/**
 * PII 检查结果。
 *
 * 后端 ``_review_approve`` 用的是 ``if not preprocess.get("pii_scrubbed")``，
 * 即**必须为 true**才允许发布；缺失同样会被 ``pii_not_scrubbed`` 拒绝。
 * 这里与后端保持同一判定，避免让用户点一个注定 422 的「通过」。
 */
export function piiState(contribution: Contribution): {
  scrubbed: boolean;
  findings: string[];
} {
  const preprocess = contribution.ai_preprocess;
  return {
    scrubbed: preprocess?.pii_scrubbed === true,
    findings: Array.isArray(preprocess?.pii_findings)
      ? preprocess.pii_findings.filter((item): item is string => typeof item === 'string')
      : [],
  };
}

/** 待确认项的 payload 摘要（JSON 单行、限长）。 */
export function describePayload(payload: Record<string, unknown>, maxLength = 160): string {
  let text: string;
  try {
    text = JSON.stringify(payload);
  } catch {
    text = String(payload);
  }
  if (!text) return '（无内容）';
  return text.length > maxLength ? `${text.slice(0, maxLength)}…` : text;
}