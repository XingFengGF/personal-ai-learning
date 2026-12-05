/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 后端 API 前缀；缺省 ``/api/v1``。 */
  readonly VITE_API_BASE_URL?: string;
  /** 生产构建是否仍展示「开发者登录」面板（'true' 开启）。 */
  readonly VITE_ENABLE_DEV_LOGIN?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}