import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

const questionsModule: FrontendModule = {
  id: 'questions',
  title: '题库',
  description: '题目列表（分页/筛选）、详情（题干、选项、折叠解析）、错题本与题目导入。',
  nav: { label: '题库', icon: 'book', order: 20 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default questionsModule;