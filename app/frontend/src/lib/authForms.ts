import { ApiError } from '@/api/errors';

export const registrationMinimum = 8;
export const passwordMinimum = 15;

export function passwordHint(minimum = passwordMinimum) {
  return minimum + '～128 个字符，可含空格，请勿使用过于简单或常见的密码。';
}

export function passwordError(raw: string, email = '', minimum = passwordMinimum) {
  const value = raw.normalize('NFC');
  const length = Array.from(value).length;
  if (length < minimum || length > 128) return '请输入 ' + minimum + '～128 个字符的密码。';
  if (value.toLowerCase() === email.trim().toLowerCase()) return '密码不能与邮箱相同。';
  return '';
}

export function confirmationError(raw: string, confirm: string) {
  if (!confirm) return '请再次输入密码。';
  return raw.normalize('NFC') === confirm.normalize('NFC') ? '' : '两次输入的密码不一致。';
}

export function emailError(raw: string) {
  const email = raw.trim();
  const [local, domain, extra] = email.split('@');
  const labels = domain?.split('.') ?? [];
  return email.length <= 254 &&
    extra === undefined &&
    /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64}$/.test(local) &&
    !local.startsWith('.') &&
    !local.endsWith('.') &&
    !local.includes('..') &&
    labels.length >= 2 &&
    labels.every((label) => /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(label)) &&
    !/^\d+$/.test(labels.at(-1)!)
    ? ''
    : '请输入有效的邮箱地址。';
}

export function authFailure(reason: unknown) {
  const rejected = reason instanceof ApiError ? reason : undefined;
  const uncertain = rejected?.ambiguous ?? true;
  return {
    code: rejected?.code,
    uncertain,
    invalid: rejected?.code === 'VALIDATION_ERROR',
    reauth: rejected?.code === 'REAUTH_REQUIRED',
    checkSession: ['CSRF_INVALID', 'USER_ACCESS_CLOSED', 'STATE_CONFLICT'].includes(
      rejected?.code ?? '',
    ),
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
