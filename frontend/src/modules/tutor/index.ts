import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * AI 导师模块（确定性 L0–L4 提示阶梯）。
 *
 * 路由：``/tutor``（选题 / 自由提问）、``/tutor/:sessionId``（对话、提示、解析、进度）。
 * 策略与 ``max_hint_level`` 都由后端 space 配置决定，前端只展示会话返回的值。
 */
const tutorModule: FrontendModule = {
  id: 'tutor',
  title: 'AI 导师',
  description: '确定性 L0–L4 提示阶梯：逐步引导、无进展判定、解析可见性校验与自述理解评估。',
  nav: { label: 'AI 导师', icon: 'spark', order: 25 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default tutorModule;