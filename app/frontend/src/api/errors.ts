import { ApiError, DEFAULT_ERROR_MESSAGES, formatErrorDisplay } from '@/lib/errorMessages';
import type { ApiErrorCode, ApiErrorPayload } from '@/types/api';

export { ApiError, DEFAULT_ERROR_MESSAGES, formatErrorDisplay };

const KNOWN_CODES: ReadonlySet<string> = new Set(Object.keys(DEFAULT_ERROR_MESSAGES));

export function normalizeErrorCode(rawCode: unknown, status?: number): ApiErrorCode {
  if (typeof rawCode === 'string' && KNOWN_CODES.has(rawCode)) {
    return rawCode as ApiErrorCode;
  }
  if (status === 403) return 'PERMISSION_DENIED';
  if (status === 404) return 'NOT_FOUND';
  if (status === 409) return 'REVISION_CONFLICT';
  if (status === 410) return 'ATTACHMENT_MISSING';
  if (status === 413) return 'FILE_TOO_LARGE';
  if (status === 415) return 'UNSUPPORTED_FILE_TYPE';
  if (status === 422) return 'INVALID_ATTACHMENT_INPUT';
  if (status === 503) return 'CODEX_UNREACHABLE';
  if (status === 507) return 'STORAGE_FULL';
  return 'UNKNOWN_ERROR';
}

/** Never flow upstream text, echoed payloads or stack traces into the workspace. */
export function responseError(status: number, body?: unknown, retryAfter?: unknown) {
  const data = body as Partial<ApiErrorPayload> | null;
  // Relays and reverse proxies can return 5xx codes outside the API contract.
  const code =
    status === 0
      ? 'NETWORK_ERROR'
      : status >= 500 && (typeof data?.code !== 'string' || !KNOWN_CODES.has(data.code))
        ? 'SERVICE_UNAVAILABLE'
        : normalizeErrorCode(data?.code, status);
  const seconds = Number(retryAfter);
  const wait = status === 429 && Number.isSafeInteger(seconds) && seconds > 0 ? seconds : undefined;
  return new ApiError(
    status,
    {
      code,
      message: wait ? `操作过于频繁，请在 ${wait} 秒后再试。` : DEFAULT_ERROR_MESSAGES[code],
      retryable: false,
      details: wait ? { retry_after: wait } : undefined,
    },
    !status || status >= 500 || !data?.code || !KNOWN_CODES.has(data.code),
  );
}
