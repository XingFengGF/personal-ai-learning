import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 设置页（个人 / 空间设置）。
 *
 * - 网关地址 / Key 只从后端环境变量读取，本页只展示「是否已配置」，**不提供**
 *   把 Key 写进数据库的输入框（后端也不接受）。
 * - 模型下拉来自网关 `GET /v1/models`，支持刷新与 `force` 重新读取。
 * - 「空间策略」区块管 platform 的 5 个配置段（tutor / aqse / capacity /
 *   parse_routing / external_egress）：`GET/PUT /platform/config/{section}`
 *   热更 + 版本历史回滚，仅 owner/admin 可写。
 */
const settingsModule: FrontendModule = {
  id: 'settings',
  title: '设置',
  description: 'AI 接入配置（网关、模型预设）与空间策略（导师/难度/容量/解析路由/出网）。',
  nav: { label: '设置', icon: 'grid', order: 91 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default settingsModule;