import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 测评模块：能力测评（10 题，不限时）+ 模拟考试（20 题，倒计时）+ 报告。
 *
 * 数据来自 ``/assessment``（创建 / 列表 / 详情 / start / answer / submit / report），
 * 题目选项由 ``GET /questions/{id}`` 只读补齐。所有 score / 判分 / 证据写入都由
 * 后端权威计算，前端只做展示。报告是 ``provisional`` 的规则结果。
 */
const assessmentModule: FrontendModule = {
  id: 'assessment',
  title: '测评',
  description: '能力测评与模拟考试：逐题作答、倒计时、交卷判分，并查看知识点掌握变化与能力雷达。',
  nav: { label: '测评', icon: 'spark', order: 35 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default assessmentModule;