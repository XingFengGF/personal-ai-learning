import type { RouteObject } from 'react-router-dom';

import LibraryPage from './LibraryPage';
import LibrarySearchPage from './LibrarySearchPage';

export const routes: RouteObject[] = [
  { index: true, element: <LibraryPage /> },
  { path: 'search', element: <LibrarySearchPage /> },
];