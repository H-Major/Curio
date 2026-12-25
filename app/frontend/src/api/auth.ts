import type {
  Authenticated,
  SessionView,
  AccountResult,
  DeviceSession,
  Endpoint,
  LoginRequest,
  NewPassword,
  PasswordRequest,
  Permission,
  RecoverRequest,
  RegisterRequest,
  SetupRequest,
} from '@/types/auth';
import type { ApiErrorCode, PersonalPage } from '@/types/api';
import { ApiError, DEFAULT_ERROR_MESSAGES } from './errors';
import { trackWrite } from '@/lib/developmentWrites';
import { callbackForm } from '@/lib/personal';
import { ManagementClient, pathId } from './admin';
import { PersonalClient } from './personal';
import type { HarnessFeatures } from '@/types/api';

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
    (user.role === 'demo'
      ? user.email === '' && value.entry === 'public' && session?.remember === false
      : text(user.email) &&
        (user.role === 'admin' || (user.role === 'user' && value.user_access_enabled))) &&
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
    (user.role === 'demo'
      ? permissions.includes('demo.preview') &&
        permissions.every((k) => k === 'workspace' || k === 'demo.preview')
      : user.role === 'admin' || permissions.every((key) => key === 'workspace')) &&
    (value.entry === 'local' || !permissions.includes('host.manage'))
  );
}

export type IdentityFetch = (path: string, options: RequestInit) => Promise<Response>;
export type Change = 'observe' | 'login' | 'refresh' | 'reauth' | 'end' | 'denied';
export interface BrowserSession {
  ready(): boolean;
  canRenew(): boolean;
  activity(): boolean;
  renew(): Promise<void>;
  unknown(): void;
}

export interface SpeechModel {
  state: 'missing' | 'downloading' | 'ready' | 'failed';
  received: number;
  total: number;
}
export type SpeechAction = 'download' | 'cancel' | 'delete';

interface Options {
  audio?: ArrayBuffer;
  signal?: AbortSignal;
  library?: string;
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT';
  body?: object;
  status?: number;
  revision?: number;
  activity?: boolean;
  // A separate, public read never borrows headers from the previous user.
  bootstrap?: boolean;
}

// Fetch can serialize Origin as null on same-origin writes under no-referrer
// (notably WebKit). Keep the exact origin, never the page path or query.
export function apiReferrerPolicy(method: string): ReferrerPolicy {
  return method === 'GET' || method === 'HEAD' ? 'no-referrer' : 'strict-origin';
}

export function connectionCheckTimeout(harness: string) {
  return callbackForm(harness) ? 160_000 : 115_000;
}

export function quotaTimeout(harness: string) {
  return callbackForm(harness) ? 95_000 : 45_000;
}

function requestTimeout(path: string, method: string) {
  if (path === '/speech/transcribe') return 85_000;
  if (path === '/admin/harness-qualifications/compare') return 130_000;
  if (path.endsWith('/native/refresh')) return 190_000;
  if (/^\/connection\/[a-zA-Z0-9_-]+\/models\/verify$/.test(path)) return 190_000;
  // The server budgets file verification and local bootstrap separately.
  if (
    (method === 'POST' &&
      /^\/connection\/(?:[a-zA-Z0-9_-]+\/)?(?:check|connect|connections|local\/confirm)$/.test(
        path,
      )) ||
    (method === 'PATCH' &&
      /^\/connection\/[a-zA-Z0-9_-]+\/connections\/[^/]+(?:\/activation)?$/.test(path))
  )
    return connectionCheckTimeout(path.split('/')[2] ?? '');
  if (
    /^\/connection\/[a-zA-Z0-9_-]+\/(program|select|uninstall)$/.test(path) ||
    /^\/admin\/harnesses\/[a-zA-Z0-9_-]+\/program\/check$/.test(path)
  )
    return 120_000;
  return 15_000;
}

function error(code: ApiErrorCode, status: number, ambiguous = false, retryAfter?: number) {
  const messages: Partial<Record<ApiErrorCode, string>> = {
    REVISION_CONFLICT: '页面信息刚有更新，请刷新后再试。',
    PERMISSION_DENIED: '没有权限执行这项操作。',
    VALIDATION_ERROR: '请检查填写的信息是否正确。',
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

export async function rejection(response: Response) {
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
  throw new DOMException('', 'AbortError');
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
  private changing?: Promise<void>;

  constructor(
    private readonly send: IdentityFetch = (path, init) => fetch(path, init),
    private readonly changed?: (view: SessionView | null, reason: Change) => void,
    private readonly browser?: BrowserSession,
  ) {}

  get view() {
    return this.current;
  }

  get admin() {
    const epoch = this.lifetime;
    return new ManagementClient(async (permission, path, options) => {
      if (epoch !== this.lifetime) stale();
      return this.managementRequest(permission, path, options);
    });
  }

  async managementRequest<T>(
    permission: Permission,
    path: string,
    options: Pick<Options, 'method' | 'body' | 'revision' | 'status' | 'library'> = {},
  ): Promise<T> {
    const view = this.authenticated();
    if (
      view.user.role !== 'admin' ||
      !view.permissions.includes(permission) ||
      (permission === 'host.manage' && view.entry !== 'local') ||
      !(path === '/settings/public-domains' || /^\/(?:admin|security|connection)\//.test(path))
    )
      throw error('PERMISSION_DENIED', 403);
    const { method, body, revision, status, library } = options;
    return this.request(path, { method, body, revision, status, library });
  }

  private publish(next: SessionView | null, reason: Change = 'observe') {
    if (
      !next ||
      identity(this.current) !== identity(next) ||
      this.current?.entry !== next.entry ||
      (this.current.state === 'authenticated' &&
        next.state === 'authenticated' &&
        this.current.user.id !== next.user.id)
    ) {
      const previous = this.lifetime;
      this.lifetime = new AbortController();
      this.checking = undefined;
      this.renewing = undefined;
      previous.abort();
    }
    this.current = next;
    this.changed?.(next, reason);
  }

  clear() {
    this.publish(null, 'denied');
  }

  get signal() {
    return this.lifetime.signal;
  }

  get changingDevice() {
    return Boolean(this.changing);
  }

  async settled() {
    if (this.changing) await this.changing;
  }

  // Capture a device before the first asynchronous step. Never adopt a later
  // login, including a new session for the very same user, when retrying.
  async authorized<T>(
    method: string,
    operation: (headers: Headers, signal: AbortSignal) => Promise<T>,
    managedCommand = false,
  ): Promise<T> {
    const epoch = this.lifetime;
    const activity = this.browser?.activity();
    const run = async (retry: boolean): Promise<T> => {
      if (epoch !== this.lifetime || (this.browser && !this.browser.ready())) stale();
      const view = this.authenticated();
      const headers = new Headers({ 'X-Session-Id': view.session.id });
      if (method !== 'GET') headers.set('X-CSRF-Token', view.csrf_token);
      if (activity && !retry) headers.set('X-Curio-Activity', '1');
      try {
        const pending = operation(headers, epoch.signal);
        const result = await (__RUN_MODE__ === 'development' && method !== 'GET'
          ? trackWrite(pending, managedCommand)
          : pending);
        if (epoch !== this.lifetime) stale();
        return result;
      } catch (reason) {
        if (epoch !== this.lifetime) stale();
        if (reason instanceof ApiError) {
          if (
            reason.code === 'SESSION_INVALID' ||
            (reason.code === 'USER_ACCESS_CLOSED' && view.user.role === 'user')
          )
            this.clear();
          else if (!retry && reason.code === 'ACCESS_EXPIRED' && this.browser) {
            await this.browser.renew();
            if (method === 'GET') return run(true);
          } else if (
            reason.status === 401 ||
            reason.code === 'CSRF_INVALID' ||
            reason.code === 'NETWORK_ERROR'
          )
            this.browser?.unknown();
        }
        throw reason;
      }
    };
    if (this.renewing) await this.renewing;
    return run(false);
  }

  private request<T>(path: string, options: Options = {}): Promise<T> {
    if (this.browser && !options.bootstrap && !['/auth/refresh', '/auth/logout'].includes(path)) {
      if (!this.browser.ready()) return Promise.reject(new DOMException('', 'AbortError'));
      if (this.current?.state === 'authenticated' && (!this.changing || !path.startsWith('/auth/')))
        return this.authorized(options.method ?? 'GET', (headers) =>
          this.exchange<T>(path, options, headers),
        );
    }
    const pending = this.exchange<T>(path, options);
    return __RUN_MODE__ === 'development' && options.method && options.method !== 'GET'
      ? trackWrite(pending)
      : pending;
  }

  private async exchange<T>(path: string, options: Options, authorized?: Headers): Promise<T> {
    const { method = 'GET', status = 200, revision, body, activity, bootstrap } = options;
    const snapshot = this.current;
    const epoch = this.lifetime;
    const headers = authorized ?? new Headers();
    if (!bootstrap && !authorized) {
      if (!snapshot) throw error('SESSION_INVALID', 401);
      if (snapshot.state !== 'anonymous') headers.set('X-Session-Id', snapshot.session.id);
      if (method !== 'GET') headers.set('X-CSRF-Token', snapshot.csrf_token);
      if (activity || (path !== '/auth/refresh' && this.browser?.activity()))
        headers.set('X-Curio-Activity', '1');
    }
    if (options.library) headers.set('X-Library-Id', options.library);
    if (path.startsWith('/connection/') || path.startsWith('/admin/'))
      headers.set('X-Harness-Contract', '2');
    if (path.startsWith('/connection/')) headers.set('X-Model-Catalog', 'paged');
    if (options.audio) headers.set('Content-Type', 'application/octet-stream');
    else if (body !== undefined) headers.set('Content-Type', 'application/json');
    if (revision !== undefined) {
      if (
        !Number.isSafeInteger(revision) ||
        revision < (path === '/admin/harness-qualifications/publications' ? 0 : 1)
      )
        throw new RangeError('修订版本无效');
      headers.set('If-Match', '"' + revision + '"');
    }
    const abort = new AbortController();
    const cancel = () => abort.abort();
    if (options.signal?.aborted) stale();
    options.signal?.addEventListener('abort', cancel, { once: true });
    const timeout = setTimeout(cancel, requestTimeout(path, method));
    epoch.signal.addEventListener('abort', cancel, { once: true });
    try {
      const response = await this.send('/api/v1' + path, {
        method,
        headers,
        cache: 'no-store',
        mode: 'same-origin',
        credentials: 'same-origin',
        redirect: 'error',
        referrerPolicy: apiReferrerPolicy(method),
        signal: abort.signal,
        body: options.audio ?? (body === undefined ? undefined : JSON.stringify(body)),
      });
      if (epoch !== this.lifetime) stale();
      if (!response.ok) throw await rejection(response);
      const provisioning =
        (path === '/auth/setup' || path === '/auth/register' || path === '/admin/demo') &&
        response.status === 202;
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
      if (options.signal?.aborted) stale();
      if (!(reason instanceof ApiError)) throw error('NETWORK_ERROR', 0, true);
      if (
        !authorized &&
        snapshot &&
        snapshot.state !== 'anonymous' &&
        ((bootstrap && reason.code === 'PERMISSION_DENIED') ||
          reason.code === 'SESSION_INVALID' ||
          (reason.code === 'USER_ACCESS_CLOSED' &&
            (snapshot.state === 'refresh_required' || snapshot.user.role === 'user')))
      )
        this.clear();
      else if (
        !authorized &&
        !bootstrap &&
        path !== '/auth/refresh' &&
        reason.code === 'ACCESS_EXPIRED'
      ) {
        // Device writes hold the Web Lock. Recheck after releasing it but
        // never resubmit the password or destructive operation.
        void this.browser?.renew();
      }
      throw reason;
    } finally {
      options.signal?.removeEventListener('abort', cancel);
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
    const epoch = this.lifetime;
    if (this.renewing) await this.renewing;
    if (epoch !== this.lifetime) stale();
    if (this.changing) throw error('STATE_CONFLICT', 409);
    const run = () => (epoch === this.lifetime ? operation() : stale());
    let finished!: () => void;
    this.changing = new Promise<void>((resolve) => (finished = resolve));
    try {
      return await (navigator.locks ? navigator.locks.request('curio.identity', run) : run());
    } finally {
      this.changing = undefined;
      finished();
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
    this.publish(next, action);
    return next;
  }

  prepareDemo(key: string) {
    return this.exclusive(() =>
      this.request<{ intent_id: string; expires_at: string }>('/auth/demo/prepare', {
        method: 'POST',
        body: { key },
      }),
    );
  }

  enterDemo(intent_id: string, confirm_switch: boolean) {
    return this.exclusive(async () => {
      const next = await this.request<Authenticated>('/auth/demo/enter', {
        method: 'POST',
        body: { intent_id, confirm_switch },
      });
      if (!isSessionView(next) || next.user?.role !== 'demo')
        throw error('SERVICE_UNAVAILABLE', 503, true);
      return next;
    });
  }

  // Hand off only a validated response to a fresh, not-yet-mounted workspace.
  adoptDemo(next: Authenticated) {
    if (this.current || !isSessionView(next) || next.user?.role !== 'demo')
      throw error('SESSION_INVALID', 401);
    this.publish(next, 'login');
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
    return this.exclusive(() => this.establish('reauth', { password: password.normalize('NFC') }));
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
      if (this.browser && !this.browser.canRenew()) stale();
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

  speechModel(action?: SpeechAction) {
    if (!action) return this.request<SpeechModel>('/speech/model');
    if (action === 'delete') return this.request<SpeechModel>('/speech/model', { method: 'DELETE' });
    return this.request<SpeechModel>('/speech/model/' + action, { method: 'POST', body: {} });
  }

  transcribe(audio: ArrayBuffer, signal: AbortSignal) {
    return this.request<{ text: string }>('/speech/transcribe', { method: 'POST', audio, signal });
  }

  async sessions() {
    this.authenticated();
    return this.request<{ items: DeviceSession[] }>('/auth/sessions');
  }

  async endpointChoices() {
    this.authenticated();
    return this.request<{ items: Endpoint[] }>('/connection/endpoints');
  }

  connections(harness: string, features?: HarnessFeatures) {
    this.authenticated();
    const epoch = this.lifetime;
    return new PersonalClient(
      harness,
      async (path, options) => {
        if (epoch !== this.lifetime) stale();
        this.authenticated();
        return this.request(path, options);
      },
      features,
    );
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
    });
  }

  async revoke(id: string) {
    const current = this.authenticated().session.id;
    const remove = () =>
      this.request<void>('/auth/sessions/' + pathId(id), { method: 'DELETE', status: 204 });
    if (current !== id) return remove();
    await this.terminate(remove);
  }

  private async terminate(remove: () => Promise<void>) {
    try {
      await this.exclusive(remove);
    } catch (reason) {
      if (reason instanceof ApiError && reason.ambiguous) this.browser?.unknown();
      throw reason;
    }
    this.publish(null, 'end');
  }

  private async end(action: 'logout' | 'logout-all' | 'password', body: object = {}) {
    if (action !== 'logout') this.authenticated();
    await this.terminate(() =>
      this.request<void>('/auth/' + action, { method: 'POST', status: 204, body }),
    );
  }

  logout() {
    return this.end('logout');
  }
  logoutAll() {
    return this.end('logout-all');
  }
  changePassword(input: PasswordRequest) {
    return this.end('password', {
      current_password: input.current_password?.normalize('NFC'),
      ...passwordBody(input),
    });
  }
}
