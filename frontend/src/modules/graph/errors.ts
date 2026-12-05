/** 错误文案辅助：保证 toast / ErrorState 都能带出后端 ``code``。 */
import { ApiError } from '../../kernel/api/client';

/**
 * 一句话错误文案：``message`` + 后端 ``code``（``ApiError.displayMessage``）。
 *
 * 例：``该接口需要 admin / teacher / owner 角色（write_requires_role）``。
 */
export function errorMessage(error: unknown, fallback = '操作失败'): string {
  if (error instanceof ApiError) return error.displayMessage;
  if (error instanceof Error) return `${fallback}：${error.message}`;
  return fallback;
}