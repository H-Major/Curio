import axios from 'axios';
import { DEFAULT_ERROR_MESSAGES, formatErrorDisplay } from '@/lib/errorMessages';
import type { ApiErrorCode, ApiErrorPayload } from '@/types/api';

export { DEFAULT_ERROR_MESSAGES, formatErrorDisplay };

const KNOWN_CODES: ReadonlySet<string> = new Set(Object.keys(DEFAULT_ERROR_MESSAGES));

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: ApiErrorCode;
  public readonly retryable: boolean;
  public readonly details?: Record<string, unknown>;

  constructor(status: number, payload: ApiErrorPayload, public readonly ambiguous = false) {
    super(payload.message || DEFAULT_ERROR_MESSAGES[payload.code] || DEFAULT_ERROR_MESSAGES.UNKNOWN_ERROR);
    this.name = 'ApiError';
    this.status = status;
    this.code = payload.code;
    this.retryable = payload.retryable;
    this.details = payload.details;
  }

  toPayload(): ApiErrorPayload {
    return {
      code: this.code,
      message: this.message,
      retryable: this.retryable,
      details: this.details,
    };
  }
}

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

export function normalizeApiError(err: unknown): ApiError {
  if (err instanceof ApiError) {
    return err;
  }
  if (axios.isAxiosError(err)) {
    const status = err.response?.status ?? 0;
    const data = err.response?.data as Partial<ApiErrorPayload> | undefined;
    if (!err.response) {
      return new ApiError(0, {
        code: 'NETWORK_ERROR',
        message: DEFAULT_ERROR_MESSAGES.NETWORK_ERROR,
        retryable: true,
      });
    }
    const code = normalizeErrorCode(data?.code, status);
    const message =
      typeof data?.message === 'string' && data.message.trim().length > 0
        ? data.message
        : DEFAULT_ERROR_MESSAGES[code];
    const retryable = typeof data?.retryable === 'boolean' ? data.retryable : status >= 500;
    return new ApiError(status, {
      code,
      message,
      retryable,
      details: data?.details,
    }, !data?.code || !KNOWN_CODES.has(data.code));
  }
  if (err instanceof Error) {
    return new ApiError(500, {
      code: 'UNKNOWN_ERROR',
      message: err.message || DEFAULT_ERROR_MESSAGES.UNKNOWN_ERROR,
      retryable: false,
    });
  }
  return new ApiError(500, {
    code: 'UNKNOWN_ERROR',
    message: DEFAULT_ERROR_MESSAGES.UNKNOWN_ERROR,
    retryable: false,
  });
}
