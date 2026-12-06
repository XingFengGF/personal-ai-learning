import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

const curriculumModule: FrontendModule = {
  id: 'curriculum',
  title: '从零学',
  description: '输入任意主题，AI 拆成概念图并排出从零开始的学习顺序。',
  nav: { label: '从零学', icon: 'library', order: 25 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default curriculumModule;
