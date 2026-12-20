import type {
  Authenticated,
  SessionView,
  AccountResult,
  DeviceSession,
  Endpoint,
  LoginRequest,
  NewPassword,
  PasswordRequest,
  RecoverRequest,
  RegisterRequest,
  SetupRequest,
} from '@/types/auth';
import type { ApiErrorCode, PersonalPage } from '@/types/api';
import { ApiError, DEFAULT_ERROR_MESSAGES } from './errors';
import { ManagementClient, pathId } from './admin';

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
  if (value.state === 'anonymous')
    return !('user' in value || 'session' in value || 'permissions' in value);
  if (!text(value.session?.id)) return false;
  if (value.state === 'refresh_required')
    return !('user' in value || 'permissions' in value) && Object.keys(value.session).length === 1;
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
    permissions.includes('workspace') &&
    (user.role === 'admin' || permissions.every((key) => key === 'workspace')) &&
    (value.entry === 'local' || !permissions.includes('host.manage'))
  );
}

export type IdentityFetch = (path: string, options: RequestInit) => Promise<Response>;
interface Options {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT';
  body?: object;
  status?: number;
  revision?: number;
  activity?: boolean;
  // A separate, public read never borrows headers from the previous user.
  bootstrap?: boolean;
}

function error(code: ApiErrorCode, status: number, ambiguous = false, retryAfter?: number) {
  const messages: Partial<Record<ApiErrorCode, string>> = {
    REVISION_CONFLICT: '记录已更新，请重新读取后再操作。',
    PERMISSION_DENIED: '没有执行此操作的权限。',
    VALIDATION_ERROR: '请检查填写的信息和请求条件。',
  };
  return new ApiError(
    status,
    {
      code,
      message: messages[code] ?? DEFAULT_ERROR_MESSAGES[code],
      retryable: false,
      details: retryAfter ? { retry_after: retryAfter } : undefined,
    },
    ambiguous,
  );
}

async function rejection(response: Response) {
  const body = await response.json().catch(() => null);
  // Never expose an upstream error page, request values, raw details or stack traces.
  const known = typeof body?.code === 'string' && Object.hasOwn(DEFAULT_ERROR_MESSAGES, body.code);
  const seconds = Number(response.headers.get('Retry-After'));
  return error(
    known ? body.code : 'SERVICE_UNAVAILABLE',
    response.status,
    !known || response.status >= 500,
    response.status === 429 && Number.isSafeInteger(seconds) && seconds > 0 ? seconds : undefined,
  );
}

function identity(view: SessionView | null) {
  return !view ? null : view.state === 'anonymous' ? 'anonymous' : view.session.id;
}

function stale(): never {
  throw new DOMException('登录状态已变化', 'AbortError');
}

function passwordBody({ password, password_confirm }: NewPassword) {
  return {
    password: password.normalize('NFC'),
    password_confirm: password_confirm.normalize('NFC'),
  };
}

function email(value: string) {
  return value.trim().toLowerCase();
}

/** One client per browser tab. Authentication material and pending work live only in memory. */
export class IdentityClient {
  private current: SessionView | null = null;
  private lifetime = new AbortController();
  private checking?: Promise<SessionView>;
  private renewing?: Promise<Authenticated>;
  private changing = false;

  constructor(
    private readonly send: IdentityFetch = (path, init) => fetch(path, init),
    private readonly changed?: (view: SessionView | null) => void,
  ) {}

  get view() {
    return this.current;
  }

  get admin() {
    const epoch = this.lifetime;
    return new ManagementClient(async (permission, path, options) => {
      if (epoch !== this.lifetime) stale();
      const view = this.authenticated();
      if (
        view.user.role !== 'admin' ||
        !view.permissions.includes(permission) ||
        (permission === 'host.manage' && view.entry !== 'local')
      )
        throw error('PERMISSION_DENIED', 403);
      return this.request(path, options);
    });
  }

  private publish(next: SessionView | null) {
    if (identity(this.current) !== identity(next) || !next) {
      const previous = this.lifetime;
      this.lifetime = new AbortController();
      this.checking = undefined;
      this.renewing = undefined;
      previous.abort();
    }
    this.current = next;
    this.changed?.(next);
  }

  clear() {
    this.publish(null);
  }

  private async request<T>(path: string, options: Options = {}): Promise<T> {
    const { method = 'GET', status = 200, revision, body, activity, bootstrap } = options;
    const snapshot = this.current;
    const epoch = this.lifetime;
    const headers = new Headers();
    if (!bootstrap) {
      if (!snapshot) throw error('SESSION_INVALID', 401);
      if (snapshot.state !== 'anonymous') headers.set('X-Session-Id', snapshot.session.id);
      if (method !== 'GET') headers.set('X-CSRF-Token', snapshot.csrf_token);
      if (activity) headers.set('X-Curio-Activity', '1');
    }
    if (body !== undefined) headers.set('Content-Type', 'application/json');
    if (revision !== undefined) {
      if (!Number.isSafeInteger(revision) || revision < 1) throw new RangeError('修订版本无效');
      headers.set('If-Match', '"' + revision + '"');
    }
    const abort = new AbortController();
    const cancel = () => abort.abort();
    const timeout = setTimeout(cancel, 15_000);
    epoch.signal.addEventListener('abort', cancel, { once: true });
    try {
      const response = await this.send('/api/v1' + path, {
        method,
        headers,
        cache: 'no-store',
        mode: 'same-origin',
        credentials: 'same-origin',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
        signal: abort.signal,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (epoch !== this.lifetime) stale();
      if (!response.ok) throw await rejection(response);
      const provisioning =
        (path === '/auth/setup' || path === '/auth/register') && response.status === 202;
      if (response.status !== status && !provisioning)
        throw error('SERVICE_UNAVAILABLE', 503, true);
      const result = status === 204 ? undefined : await response.json();
      if (epoch !== this.lifetime) stale();
      if (abort.signal.aborted) throw error('NETWORK_ERROR', 0, true);
      if (
        status === 201 &&
        (path === '/auth/setup' || path === '/auth/register') &&
        result?.state !== (provisioning ? 'provisioning' : 'active')
      )
        throw error('SERVICE_UNAVAILABLE', 503, true);
      return result;
    } catch (reason) {
      if (epoch !== this.lifetime) stale();
      if (!(reason instanceof ApiError)) throw error('NETWORK_ERROR', 0, true);
      if (
        snapshot &&
        snapshot.state !== 'anonymous' &&
        (reason.code === 'SESSION_INVALID' ||
          (reason.code === 'USER_ACCESS_CLOSED' &&
            (snapshot.state === 'refresh_required' || snapshot.user.role === 'user')))
      )
        this.clear();
      throw reason;
    } finally {
      clearTimeout(timeout);
      epoch.signal.removeEventListener('abort', cancel);
    }
  }

  check(): Promise<SessionView> {
    if (this.checking) return this.checking;
    const previous = this.current;
    const pending = this.request<SessionView>('/auth/session', { bootstrap: true })
      .then((view) => {
        if (this.current !== previous) stale();
        if (!isSessionView(view)) throw error('SERVICE_UNAVAILABLE', 503);
        this.publish(view);
        return view;
      })
      .finally(() => {
        if (this.checking === pending) this.checking = undefined;
      });
    this.checking = pending;
    return pending;
  }

  private anonymous() {
    if (this.current?.state !== 'anonymous') throw error('STATE_CONFLICT', 409);
  }

  private authenticated() {
    if (this.current?.state !== 'authenticated') throw error('SESSION_INVALID', 401);
    return this.current;
  }

  // Serialize operations that can replace or clear the HTTP-only cookies. Recheck the
  // captured generation after waiting. Browsers without Web Locks use server races.
  private async exclusive<T>(operation: () => Promise<T>): Promise<T> {
    if (this.changing) throw error('STATE_CONFLICT', 409);
    const epoch = this.lifetime;
    const run = () => (epoch === this.lifetime ? operation() : stale());
    this.changing = true;
    try {
      return await (navigator.locks ? navigator.locks.request('curiotree.identity', run) : run());
    } finally {
      this.changing = false;
    }
  }

  private async establish(action: 'login' | 'reauth' | 'refresh', body: object, activity = false) {
    const expected = this.current;
    const next = await this.request<Authenticated>('/auth/' + action, {
      method: 'POST',
      body,
      activity,
    });
    if (
      !isSessionView(next) ||
      next.state !== 'authenticated' ||
      next.entry !== expected?.entry ||
      (action !== 'login' && identity(expected) !== next.session.id) ||
      (expected?.state === 'authenticated' && next.user.id !== expected.user.id)
    ) {
      this.clear();
      throw error('SERVICE_UNAVAILABLE', 503, true);
    }
    this.publish(next);
    return next;
  }

  async setup(input: SetupRequest) {
    this.anonymous();
    if (this.current?.entry !== 'local' || !this.current.setup_required)
      throw error('PERMISSION_DENIED', 403);
    return this.request<AccountResult>('/auth/setup', {
      method: 'POST',
      status: 201,
      body: { email: email(input.email), setup_code: input.setup_code, ...passwordBody(input) },
    });
  }

  async register(input: RegisterRequest) {
    this.anonymous();
    return this.request<AccountResult>('/auth/register', {
      method: 'POST',
      status: 201,
      body: { email: email(input.email), invite_code: input.invite_code, ...passwordBody(input) },
    });
  }

  async recover(input: RecoverRequest) {
    this.anonymous();
    return this.request<void>('/auth/recover', {
      method: 'POST',
      status: 204,
      body: {
        email: email(input.email),
        recovery_code: input.recovery_code,
        ...passwordBody(input),
      },
    });
  }

  async login({ email: raw, password, remember }: LoginRequest) {
    this.anonymous();
    return this.exclusive(() =>
      this.establish('login', { email: email(raw), password: password.normalize('NFC'), remember }),
    );
  }

  async reauth(password: string) {
    this.authenticated();
    return this.exclusive(() =>
      this.establish('reauth', { password: password.normalize('NFC') }, true),
    );
  }

  refresh(activity = false): Promise<Authenticated> {
    if (this.renewing) return this.renewing;
    const original = this.current;
    if (!original || original.state === 'anonymous')
      return Promise.reject(error('SESSION_INVALID', 401));
    const pending = this.exclusive(async () => {
      // A bootstrap request started outside the lock may still describe the previous
      // rotation. Only a new read under the lock can confirm the current cookie jar.
      if (this.checking) await this.checking;
      if (identity(this.current) !== identity(original)) stale();
      const latest = await this.check();
      if (identity(latest) !== identity(original)) stale();
      if (
        latest.state === 'authenticated' &&
        (original.state === 'refresh_required' ||
          latest.session.access_expires_at !== original.session.access_expires_at)
      )
        return latest;
      try {
        return await this.establish('refresh', {}, activity);
      } catch (reason) {
        if (!(reason instanceof ApiError) || reason.code !== 'REFRESH_RACE') throw reason;
        await new Promise((resolve) => setTimeout(resolve, 150));
        const after = await this.check();
        if (identity(after) !== identity(original)) stale();
        if (after.state !== 'authenticated') throw reason;
        return after;
      }
    }).finally(() => {
      if (this.renewing === pending) this.renewing = undefined;
    });
    this.renewing = pending;
    return pending;
  }

  async sessions() {
    this.authenticated();
    return this.request<{ items: DeviceSession[] }>('/auth/sessions');
  }

  async endpointChoices() {
    this.authenticated();
    return this.request<{ items: Endpoint[] }>('/connection/endpoints');
  }

  async personalPage(harness: string) {
    this.authenticated();
    return this.request<PersonalPage>('/connection/' + pathId(harness));
  }

  async setPersonalEnabled(harness: string, revision: number, enabled: boolean) {
    this.authenticated();
    return this.request<PersonalPage>('/connection/' + pathId(harness) + '/activation', {
      method: 'PATCH',
      revision,
      body: { enabled },
      activity: true,
    });
  }

  async revoke(id: string) {
    const current = this.authenticated().session.id;
    const remove = () =>
      this.request<void>('/auth/sessions/' + pathId(id), { method: 'DELETE', status: 204 });
    if (current !== id) return remove();
    await this.exclusive(remove);
    this.clear();
  }

  private async end(action: 'logout' | 'logout-all' | 'password', body: object = {}) {
    if (action !== 'logout') this.authenticated();
    await this.exclusive(() =>
      this.request<void>('/auth/' + action, { method: 'POST', status: 204, body }),
    );
    this.clear();
  }

  logout() {
    return this.end('logout');
  }
  logoutAll() {
    return this.end('logout-all');
  }
  changePassword(input: PasswordRequest) {
    return this.end('password', {
      current_password: input.current_password.normalize('NFC'),
      ...passwordBody(input),
    });
  }
}
