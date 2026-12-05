/** 展示用文案映射（只做翻译，不做业务计算）。 */

const TASK_TYPE_LABELS: Record<string, { label: string; tone: string }> = {
  new: { label: '新学', tone: 'violet' },
  review: { label: '复习', tone: 'sky' },
  ability: { label: '能力训练', tone: 'emerald' },
  exam_prep: { label: '备考', tone: 'amber' },
  retest: { label: '复测', tone: 'amber' },
  other: { label: '其他', tone: 'slate' },
};

export function taskTypeMeta(type: string): { label: string; tone: string } {
  return TASK_TYPE_LABELS[type] ?? { label: type || '任务', tone: 'slate' };
}

const TASK_STATUS_LABELS: Record<string, string> = {
  pending: '待开始',
  in_progress: '进行中',
  done: '已完成',
  postponed: '已顺延',
  cancelled: '已取消',
};

export function taskStatusLabel(status: string): string {
  return TASK_STATUS_LABELS[status] ?? status;
}

/** ISO → 本地「月-日 时:分」；无效值原样返回，避免显示 Invalid Date。 */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '不限时';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** 从任务 payload 里挑出可能存在的题目 id（不同任务类型字段不同）。 */
export function extractQuestionId(payload: Record<string, unknown>): string | null {
  const direct = payload['question_id'];
  if (typeof direct === 'string' && direct) return direct;

  const list = payload['question_ids'];
  if (Array.isArray(list)) {
    const first = list.find((item): item is string => typeof item === 'string' && item !== '');
    if (first) return first;
  }
  return null;
}

export function extractKnowledgePointId(payload: Record<string, unknown>): string | null {
  const value = payload['knowledge_point_id'];
  return typeof value === 'string' && value ? value : null;
}

export function percent(value: number): string {
  return `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
}