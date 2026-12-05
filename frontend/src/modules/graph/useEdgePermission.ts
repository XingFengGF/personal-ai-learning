/**
 * 边权重编辑权限：按 ``GET /identity/auth/me`` 的
 * ``user.platform_role`` **或** 当前 space 的 ``role`` 判断。
 *
 * - 命中 ``admin`` / ``teacher`` / ``owner`` 任一 → 显示编辑入口；
 * - 请求失败 / 加载中 → **隐藏**（宁可不给入口，也不给一个点了就 403 的按钮）；
 * - 同时记下「空间角色是否够」：平台管理员在 member 空间里能看到入口，
 *   但保存大概率被后端 ``write_requires_role`` 拒掉，页面会给出提示。
 *
 * 这里直接调 ``me()``（而不是只读 AuthProvider 的缓存）有两个原因：
 * 1. 权限判断需要「当前 space 的角色」，而 AuthProvider 的 ``role`` 已做兜底
 *    （缺失时填 ``member``），这里要区分「明确 member」和「没拿到」；
 * 2. 切换 space 后 ``me()`` 会给出新的 ``current_space_id``，权限随之刷新。
 */
import { useMemo } from 'react';

import { me } from '../../kernel/api/identity';
import { useAuth } from '../../kernel/auth/useAuth';
import { useAsyncData } from '../../kernel/hooks/useAsyncData';

/** 后端 ``WRITE_ROLES``（knowledge/api.py）：能改公共图谱的三个角色。 */
export const WRITE_ROLES = ['admin', 'teacher', 'owner'] as const;

const WRITE_ROLE_SET = new Set<string>(WRITE_ROLES);

export interface EdgePermission {
  /** 权限还在判定中（此时不渲染编辑入口，避免闪烁）。 */
  loading: boolean;
  /** 是否渲染编辑入口（平台角色或空间角色任一够格）。 */
  canEdit: boolean;
  /** 平台角色够格（``user.platform_role``）。 */
  platformAllows: boolean;
  /** 当前 space 角色够格（后端实际校验的就是这个）。 */
  spaceAllows: boolean;
  platformRole: string | null;
  spaceRole: string | null;
  /** 本次判定是否失败（失败 → 隐藏入口）。 */
  denied: boolean;
}

export function useEdgePermission(): EdgePermission {
  const { currentSpaceId } = useAuth();

  // 用普通请求（不 skip）：和页面其它请求一致，令牌快过期时 client 会先刷新一次，
  // 避免「刚过 5 分钟就把管理员的编辑入口藏起来」；网络失败 / 401 时 query.error 非空 → 隐藏。
  const query = useAsyncData(() => me(), [currentSpaceId]);

  return useMemo<EdgePermission>(() => {
    const data = query.data;
    const loading = query.loading;
    const failed = query.error !== null || data === null;

    const platformRole = data?.user.platform_role ?? null;
    const spaceRole = resolveSpaceRole(data, currentSpaceId);

    const platformAllows = platformRole !== null && WRITE_ROLE_SET.has(platformRole);
    const spaceAllows = spaceRole !== null && WRITE_ROLE_SET.has(spaceRole);

    return {
      loading,
      canEdit: !loading && !failed && (platformAllows || spaceAllows),
      platformAllows,
      spaceAllows,
      platformRole,
      spaceRole,
      denied: !loading && failed,
    };
  }, [query.data, query.error, query.loading, currentSpaceId]);
}

type MeData = Awaited<ReturnType<typeof me>> | null;

function resolveSpaceRole(data: MeData, fallbackSpaceId: string | null): string | null {
  if (data === null) return null;
  const spaceId = data.current_space_id ?? fallbackSpaceId;
  if (!spaceId) return null;
  return data.spaces.find((item) => item.space.space_id === spaceId)?.role ?? null;
}