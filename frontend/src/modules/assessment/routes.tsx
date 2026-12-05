import type { RouteObject } from 'react-router-dom';

import AssessmentListPage from './AssessmentListPage';
import AssessmentReportPage from './AssessmentReportPage';
import AssessmentRunnerPage from './AssessmentRunnerPage';

/**
 * 路由（相对 ``/assessment``）：
 * - ``/assessment``                         列表 + 创建
 * - ``/assessment/:assessmentId``           开始 / 逐题作答 / 交卷
 * - ``/assessment/:assessmentId/report``    报告（未交卷时 409，页面提示先交卷）
 */
export const routes: RouteObject[] = [
  { index: true, element: <AssessmentListPage /> },
  { path: ':assessmentId/report', element: <AssessmentReportPage /> },
  { path: ':assessmentId', element: <AssessmentRunnerPage /> },
];