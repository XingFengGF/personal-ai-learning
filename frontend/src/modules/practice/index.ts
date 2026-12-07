import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

const practiceModule: FrontendModule = {
  id: 'practice',
  title: '练习',
  description: '选一道题作答：提交证据、展示证据权重与五级掌握状态变化。',
  nav: { label: '练习', icon: 'practice', order: 15 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default practiceModule;