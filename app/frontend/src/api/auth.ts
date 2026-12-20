import type { SessionView } from '@/types/auth';

function text(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0;
}

function isSessionView(value: SessionView): boolean {
  if (
    !value ||
    !text(value.csrf_token) ||
    typeof value.user_access_enabled !== 'boolean' ||
    !(value.entry === 'local'
      ? typeof value.setup_required === 'boolean'
      : value.entry === 'public' && value.setup_required === undefined)
  )
    return false;
  if (value.state === 'anonymous') return true;
  if (!text(value.session?.id)) return false;
  if (value.state === 'refresh_required') return true;
  const { user, session, permissions } = value;
  return (
    value.state === 'authenticated' &&
    text(user?.id) &&
    text(user.email) &&
    (user.role === 'admin' || (user.role === 'user' && value.user_access_enabled)) &&
    !value.setup_required &&
    typeof session.remember === 'boolean' &&
    [
      session.access_expires_at,
      session.idle_expires_at,
      session.absolute_expires_at,
      session.reauth_until,
    ].every((timestamp) => text(timestamp) && Number.isFinite(Date.parse(timestamp))) &&
    Array.isArray(permissions) &&
    permissions.every(text) &&
    permissions.includes('workspace')
  );
}

export async function readSession(): Promise<SessionView> {
  const response = await fetch('/api/v1/auth/session', {
    cache: 'no-store',
    credentials: 'same-origin',
    mode: 'same-origin',
    redirect: 'error',
    signal: AbortSignal.timeout(15_000),
  });
  if (response.status !== 200) throw new Error('无法确认登录状态');
  const value: SessionView = await response.json();
  if (!isSessionView(value)) throw new Error('登录状态不完整');
  return value;
}
