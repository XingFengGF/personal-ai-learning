/**
 * admin 模块的「space 上下文」闸门。
 *
 * 背景（空库死锁）：admin 模块原本 ``requiresSpace: true``，于是**没有任何空间
 * 时连管理员都进不来**，而建空间的能力恰恰在 admin 里 —— 死锁。
 * 现在 admin 模块声明 ``requiresSpace: false``（见 ``./index.ts``），由页面自己
 * 决定要不要 space：
 *
 * - ``/admin/spaces``：**不需要** space（``GET /identity/spaces`` 只要求登录态），
 *   所以空库管理员能直接在这里建第一个空间；
 * - ``/admin``、``/admin/review``、``/admin/users`` 里的
 *   ``/platform/confirmations``、``/questions/contributions`` 等接口是
 *   ``space_guard`` 保护的，没有 space 必 401：用本组件复用 kernel 的
 *   ``SpaceRequired``（它现在带「创建空间」表单，成功后直接 switchSpace 进入）。
 *
 * 注意：``/admin/users`` 虽然只调 ``/identity/admin/users``（不要求 space），
 * 但它属于「管理控制台」的一部分，且激活后用户仍需要一个空间才能用业务模块，
 * 这里同样挂了闸门，让空库管理员先建空间再激活账号。
 */
import type { ReactElement, ReactNode } from 'react';

import { useAuth } from '../../kernel/auth/useAuth';
import { SpaceRequired } from '../../kernel/ui/SpaceRequired';

export function AdminSpaceGate({ children }: { children: ReactNode }): ReactElement {
  const { currentSpaceId } = useAuth();
  if (!currentSpaceId) return <SpaceRequired moduleTitle="管理" />;
  return <>{children}</>;
}