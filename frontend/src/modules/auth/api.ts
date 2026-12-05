/**
 * auth 模块的 API 面。
 *
 * 登录 / 注册 / switch-space 的真正实现位于 ``kernel/api/identity.ts``：
 * ``AuthProvider`` 必须在任何模块页面之前就可用，而模块页面只用 ``useAuth()``，
 * 不直接打这些接口。
 *
 * 这里只保留「页面需要、但不该进 provider」的纯前端工具：开发者登录的 UUID
 * 校验与生成（后端对非法 UUID 直接 401 ``invalid_dev_header``，本地先拦掉）。
 * 实现下沉到 ``kernel/utils/uuid``，practice 手填 question_id 也复用它。
 */

export { createUuid, isUuid } from '../../kernel/utils/uuid';