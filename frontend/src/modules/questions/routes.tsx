import type { RouteObject } from 'react-router-dom';

import QuestionDetailPage from './QuestionDetailPage';
import QuestionImportPage from './QuestionImportPage';
import QuestionListPage from './QuestionListPage';
import WrongBookPage from './WrongBookPage';

/**
 * 模块路由（挂在 ``/questions`` 下）。
 *
 * 静态路径写在动态 ``:questionId`` 之前：react-router 本身按匹配分数排序，
 * 这里显式前置只是让清单读起来没有歧义（``/questions/wrongbook`` 不会被当成
 * 一个叫 "wrongbook" 的 questionId）。
 */
export const routes: RouteObject[] = [
  { index: true, element: <QuestionListPage /> },
  { path: 'wrongbook', element: <WrongBookPage /> },
  { path: 'import', element: <QuestionImportPage /> },
  { path: ':questionId', element: <QuestionDetailPage /> },
];