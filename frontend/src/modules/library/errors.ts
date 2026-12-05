/** 把任意异常收敛成 ``ApiError``，保证 toast 能显示后端 ``code``。 */
import { ApiError } from '../../kernel/api/client';

export function asApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError({
    status: 0,
    code: 'unexpected_error',
    message: error instanceof Error ? error.message : String(error),
  });
}

/** 一句话错误文案：``message`` + 后端 code（与 ``ApiError.displayMessage`` 同义）。 */
export function errorMessage(error: unknown, fallback = '操作失败'): string {
  if (error instanceof ApiError) return error.displayMessage;
  if (error instanceof Error) return `${fallback}：${error.message}`;
  return fallback;
}