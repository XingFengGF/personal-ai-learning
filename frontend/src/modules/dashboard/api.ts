/** dashboard 的数据获取：今日任务 + 知识点认知状态。 */
import { api } from '../../kernel/api/client';
import type { KnowledgeStateList, Task } from '../../kernel/api/types';

/** ``GET /planning/tasks/today`` */
export function listTodayTasks(): Promise<Task[]> {
  return api.get<Task[]>('/planning/tasks/today');
}

/** ``GET /attempts/states/knowledge``（账号级；缺省查本人） */
export function listKnowledgeStates(): Promise<KnowledgeStateList> {
  return api.get<KnowledgeStateList>('/attempts/states/knowledge');
}

/** ``GET /planning/capacity/today``：当天配额与已分配（用于负荷提示）。 */
export interface CapacityToday {
  day: string;
  user_id: string;
  allocated_new: number;
  allocated_review: number;
  allocated_other: number;
  total: number;
  used_minutes: number;
  quota: number;
  remaining: number;
  caps: Record<string, unknown>;
}

export function getCapacityToday(): Promise<CapacityToday> {
  return api.get<CapacityToday>('/planning/capacity/today');
}