import type { RouteObject } from 'react-router-dom';

import SettingsPage from './SettingsPage';

export const routes: RouteObject[] = [{ index: true, element: <SettingsPage /> }];