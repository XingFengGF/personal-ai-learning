import type { RouteObject } from 'react-router-dom';

import TutorHomePage from './TutorHomePage';
import TutorSessionPage from './TutorSessionPage';

export const routes: RouteObject[] = [
  { index: true, element: <TutorHomePage /> },
  { path: ':sessionId', element: <TutorSessionPage /> },
];