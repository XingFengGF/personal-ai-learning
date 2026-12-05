/**
 * 本模块的 API 层。
 *
 * 约定：
 * - 只用 ``kernel/api/client`` 的 ``api.get/post/patch/delete``（统一鉴权、错误信封、401）；
 * - 路径相对 ``VITE_API_BASE_URL``（默认 ``/api/v1``），例如后端挂载在
 *   ``/api/v1/__module_name__``，这里就写 ``'/__module_name__/items'``；
 * - 返回值用 ``kernel/api/types.ts`` 里的 DTO，或在本文件声明本模块 DTO。
 */
import { api } from '../../kernel/api/client';

export interface DemoItem {
  id: string;
  title: string;
  detail: string;
}

const MODULE_PATH = '/__module_name__';

/**
 * TODO：把这里的 mock 换成真实请求，例如：
 *
 *   export function listItems(): Promise<DemoItem[]> {
 *     return api.get<DemoItem[]>(`${MODULE_PATH}/items`, { query: { limit: 20 } });
 *   }
 */
export function listDemoItems(): Promise<DemoItem[]> {
  return new Promise((resolve) => {
    window.setTimeout(() => {
      resolve([
        { id: 'demo-1', title: '这是模板数据', detail: '把 api.ts 的 listDemoItems 换成真实接口即可。' },
        { id: 'demo-2', title: '路由已自动挂载', detail: `挂载点是 ${MODULE_PATH}，不需要改 App.tsx。` },
        { id: 'demo-3', title: '导航已自动出现', detail: 'manifest 里的 nav.order 决定排序。' },
      ]);
    }, 280);
  });
}

export { MODULE_PATH, api };