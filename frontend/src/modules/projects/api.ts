/**
 * projects 模块的数据层（后端挂在 ``/api/v1/projects``）。
 *
 * 约定：
 * - 只依赖 ``kernel/api/client``（统一鉴权、refresh、错误信封），不 import 其他业务模块；
 * - ``client`` 只暴露 ``api.get/api.post``，PATCH / DELETE 必须走底层 ``request``；
 * - 后端 Pydantic 模型是 ``extra="forbid"``：调用方只能传 schema 声明过的键，
 *   ``JSON.stringify`` 会丢掉 ``undefined``，所以「不传某字段」= 不改它。
 *
 * 权限（由后端强制，前端只做体验降级）：
 * - 读：space 内可见（非管理员只能看到自己创建的项目）；
 * - 写：``PATCH/DELETE /projects/{id}``、里程碑写操作都要求「创建者或平台管理员」，
 *   否则 403 ``project_forbidden``。
 */
import { api, request } from '../../kernel/api/client';
import type {
  DeleteOut,
  Milestone,
  MilestoneCompletePayload,
  MilestoneCreatePayload,
  MilestonePatchPayload,
  Project,
  ProjectCreatePayload,
  ProjectList,
  ProjectPatchPayload,
  ProjectSummary,
} from './types';

/** 后端路由前缀（``app/modules/projects/api.py`` 挂载在 ``/api/v1/projects``）。 */
export const MODULE_PATH = '/projects';

function idPath(id: string): string {
  return encodeURIComponent(id);
}

export interface ListProjectsParams {
  /** active | completed | archived；不传 = 全部。 */
  status?: string | null;
  project_type?: string | null;
  limit?: number;
  offset?: number;
}

/** ``GET /projects?status=&project_type=&limit=&offset=`` */
export function listProjects(params: ListProjectsParams = {}): Promise<ProjectList> {
  return api.get<ProjectList>(MODULE_PATH, {
    query: {
      status: params.status ?? null,
      project_type: params.project_type ?? null,
      limit: params.limit ?? 100,
      offset: params.offset ?? 0,
    },
  });
}

/** ``POST /projects`` → 201（初始状态恒为 active）。 */
export function createProject(payload: ProjectCreatePayload): Promise<Project> {
  return api.post<Project>(MODULE_PATH, payload);
}

/** ``GET /projects/{id}`` */
export function getProject(projectId: string): Promise<Project> {
  return api.get<Project>(`${MODULE_PATH}/${idPath(projectId)}`);
}

/** ``PATCH /projects/{id}``（状态机由后端校验，非法迁移返回 409）。 */
export function updateProject(
  projectId: string,
  payload: ProjectPatchPayload,
): Promise<Project> {
  return request<Project>(`${MODULE_PATH}/${idPath(projectId)}`, {
    method: 'PATCH',
    json: payload,
  });
}

/** ``DELETE /projects/{id}``（级联删除里程碑）。 */
export function deleteProject(projectId: string): Promise<DeleteOut> {
  return request<DeleteOut>(`${MODULE_PATH}/${idPath(projectId)}`, { method: 'DELETE' });
}

// ------------------------------------------------------------------ 里程碑

/** ``GET /projects/{id}/milestones``（按 order 升序）。 */
export function listMilestones(projectId: string): Promise<Milestone[]> {
  return api.get<Milestone[]>(`${MODULE_PATH}/${idPath(projectId)}/milestones`);
}

/** ``POST /projects/{id}/milestones`` → 201（order 省略时追加到末尾）。 */
export function createMilestone(
  projectId: string,
  payload: MilestoneCreatePayload,
): Promise<Milestone> {
  return api.post<Milestone>(`${MODULE_PATH}/${idPath(projectId)}/milestones`, payload);
}

/** ``PATCH /projects/{id}/milestones/{mid}``。 */
export function updateMilestone(
  projectId: string,
  milestoneId: string,
  payload: MilestonePatchPayload,
): Promise<Milestone> {
  return request<Milestone>(
    `${MODULE_PATH}/${idPath(projectId)}/milestones/${idPath(milestoneId)}`,
    { method: 'PATCH', json: payload },
  );
}

/**
 * ``POST /projects/{id}/milestones/{mid}/complete``
 *
 * 幂等：已完成的里程碑重复调用不会覆盖首次证据；后端只写
 * ``project_milestones.evidence``，不会伪造 kernel 作答事件。
 */
export function completeMilestone(
  projectId: string,
  milestoneId: string,
  payload: MilestoneCompletePayload,
): Promise<Milestone> {
  return api.post<Milestone>(
    `${MODULE_PATH}/${idPath(projectId)}/milestones/${idPath(milestoneId)}/complete`,
    payload,
  );
}

// -------------------------------------------------------------------- 概览

/** ``GET /projects/{id}/summary``：进度 / 完成数 / E6 证据计数 / 下一个里程碑。 */
export function getProjectSummary(projectId: string): Promise<ProjectSummary> {
  return api.get<ProjectSummary>(`${MODULE_PATH}/${idPath(projectId)}/summary`);
}