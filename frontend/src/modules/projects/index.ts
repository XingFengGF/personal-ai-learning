import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 「项目实践」模块（id 必须等于目录名 ``projects``）。
 *
 * - 挂载点 ``/projects``；``requiresSpace: true``：没有 space 时由 ModuleOutlet
 *   统一渲染「请选择学习空间」；
 * - 数据来自后端 ``/api/v1/projects``：项目 CRUD、里程碑 CRUD、里程碑完成（E6 证据）
 *   与项目概览；
 * - 写操作只允许项目创建者或平台管理员，页面据此渲染只读视图。
 */
const projectsModule: FrontendModule = {
  id: 'projects',
  title: '项目实践',
  description: '项目 → 里程碑 → E6 证据：把学习成果落成可交付的项目实践。',
  nav: { label: '项目实践', icon: 'grid', order: 50 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default projectsModule;