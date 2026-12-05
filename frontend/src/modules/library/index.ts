import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

/**
 * 知识库模块（文档接入 ingestion）。
 *
 * 路由：``/library``（文档列表 / 上传 / 解析进度）、``/library/search``（混合检索）。
 * 所有接口都在 ``/api/v1/ingestion`` 下；解析是异步任务，前端只轮询状态。
 */
const libraryModule: FrontendModule = {
  id: 'library',
  title: '知识库',
  description: '上传文本 → 自动解析切块建索引 → 混合检索（关键词 + 向量 + 元数据 RRF）。',
  nav: { label: '知识库', icon: 'book', order: 40 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default libraryModule;