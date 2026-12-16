import axios from 'axios';
import { DEFAULT_ERROR_MESSAGES, formatErrorDisplay } from '@/lib/errorMessages';
import type { ApiErrorCode, ApiErrorPayload } from '@/types/api';

export { DEFAULT_ERROR_MESSAGES, formatErrorDisplay };

const KNOWN_CODES: ReadonlySet<string> = new Set<ApiErrorCode>([
  'LIBRARY_CHANGED',
  'VALIDATION_ERROR',
  'CATALOG_CONFLICT',
  'IMPACT_CHANGED',
  'INVALID_ORDER',
  'PROJECT_TITLE_TAKEN',
  'LAST_ACTIVE_PROJECT',
  'INVALID_PROJECT_STATE',
  'PROJECT_ARCHIVED',
  'PENDING_DELETE',
  'PENDING_DELETIONS',
  'OPERATION_CLOSED',
  'UNDO_EXPIRED',
  'HISTORICAL_VERSION_READ_ONLY',
  'BRANCH_BUSY',
  'HAS_DESCENDANT_ANCHOR',
  'REVISION_CONFLICT',
  'KEY_CONFLICT',
  'INVALID_ANCHOR',
  'INPUT_TOO_LONG',
  'UNSUPPORTED_EFFORT',
  'HARNESS_UNAVAILABLE',
  'MODEL_VISIBILITY_CONFLICT',
  'MODEL_UNAVAILABLE',
  'LOGOUT_FAILED',
  'CODEX_UNREACHABLE',
  'SEARCH_UNAVAILABLE',
  'PREFERENCE_CONFLICT',
  'HARNESS_MISMATCH',
  'SUMMARY_NOT_CONFIGURED',
  'SUMMARY_UNAVAILABLE',
  'SUMMARY_CALL_LIMIT',
  'SUMMARY_TIMEOUT',
  'SUMMARY_NO_PROGRESS',
  'SUMMARY_CANCELLED',
  'SUMMARY_FAILED',
  'PERMISSION_DENIED',
  'NOT_FOUND',
  'DRAFT_CONFLICT',
  'DRAFT_LOCKED',
  'UPLOAD_CONFLICT',
  'ATTACHMENT_NOT_READY',
  'ATTACHMENT_MISSING',
  'FILE_TOO_LARGE',
  'UNSUPPORTED_FILE_TYPE',
  'PREVIEW_UNAVAILABLE',
  'TOO_MANY_FILES',
  'EMPTY_FILE',
  'INVALID_FILE',
  'ENCRYPTED_FILE',
  'SIZE_MISMATCH',
  'INVALID_ATTACHMENT_INPUT',
  'INVALID_BACKUP',
  'FILE_READER_UNAVAILABLE',
  'STORAGE_FULL',
  'UPLOAD_INTERRUPTED',
  'NETWORK_ERROR',
  'UNKNOWN_ERROR',
]);

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: ApiErrorCode;
  public readonly retryable: boolean;
  public readonly details?: Record<string, unknown>;

  constructor(status: number, payload: ApiErrorPayload) {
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
    });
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
