import { ApiError } from '@/api/errors';

export const passwordMinimum = 8;

export function passwordHint(context: 'setup' | 'change', minimum = passwordMinimum) {
  const spaceHint = context === 'change' ? '可含空格，' : '';
  return `${minimum}～128 个字符，${spaceHint}请勿使用过于简单或常见的密码。`;
}

export function passwordError(raw: string, minimum = passwordMinimum) {
  const value = raw.normalize('NFC');
  const length = Array.from(value).length;
  if (length < minimum || length > 128) return '请输入 ' + minimum + '～128 个字符的密码。';
  return '';
}

export function confirmationError(raw: string, confirm: string) {
  if (!confirm) return '请再次输入密码。';
  return raw.normalize('NFC') === confirm.normalize('NFC') ? '' : '两次输入的密码不一致。';
}

export function authFailure(reason: unknown) {
  const rejected = reason instanceof ApiError ? reason : undefined;
  const uncertain = rejected?.ambiguous ?? true;
  return {
    code: rejected?.code,
    uncertain,
    invalid: rejected?.code === 'VALIDATION_ERROR',
    checkSession: ['CSRF_INVALID', 'STATE_CONFLICT'].includes(rejected?.code ?? ''),
    reload: uncertain || [403, 404, 409, 412, 428].includes(rejected?.status ?? 0),
  };
}

export function authMessage(reason: unknown, fallback: string) {
  if (!(reason instanceof ApiError)) return fallback;
  const delay = reason.details?.retry_after;
  if (reason.code === 'RATE_LIMITED' && typeof delay === 'number' && delay > 0) {
    return '操作过于频繁，请在 ' + Math.ceil(delay) + ' 秒后重试。';
  }
  return reason.ambiguous ? fallback : reason.message;
}
