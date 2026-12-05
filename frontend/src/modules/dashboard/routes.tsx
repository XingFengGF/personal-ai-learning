import type { RouteObject } from 'react-router-dom';

import DashboardPage from './DashboardPage';

export const routes: RouteObject[] = [{ index: true, element: <DashboardPage /> }];