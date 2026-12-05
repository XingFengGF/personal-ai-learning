import type { RouteObject } from 'react-router-dom';

import DiagnosisPage from './DiagnosisPage';
import DiagnosisSessionPage from './DiagnosisSessionPage';

/**
 * 模块路由（挂在 ``/diagnosis`` 下）。
 *
 * - ``/diagnosis``：入口（说明 + 开始 / 继续上次 / 用会话 ID 打开）；
 * - ``/diagnosis/:sessionId``：单次会话（逐题 → 停止 → 三档结论）。
 */
export const routes: RouteObject[] = [
  { index: true, element: <DiagnosisPage /> },
  { path: ':sessionId', element: <DiagnosisSessionPage /> },
];