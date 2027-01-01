import { checkedBase, type MachineEndpoint } from '@/remote/scope';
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
} from '@/types/auth';
import type { ApiErrorCode, PersonalPage } from '@/types/api';
import { ApiError, DEFAULT_ERROR_MESSAGES } from './errors';
import { localHttpOnly } from '@/lib/publicDomains';
import { trackWrite } from '@/lib/developmentWrites';
import { callbackForm } from '@/lib/personal';
import { ManagementClient, pathId } from './admin';
import { PersonalClient } from './personal';
import type { KeyChange, KeyPage, KeyState } from '@/types/apiKeys';
import type { HarnessFeatures } from '@/types/api';

function text(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0;
}

function isSessionView(value: SessionView): boolean {
  if (
    !value ||
    !text(value.csrf_token) ||
    (value.local_auto !== undefined &&
      (value.local_auto !== true ||
        value.entry !== 'local' ||
        (value.state === 'anonymous' && value.setup_required))) ||
    value.user_access_enabled !== false ||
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
    user.email === '' &&
    (user.role === 'demo'
      ? value.entry === 'public' && session?.remember === false
      : user.role === 'admin') &&
    (!value.setup_required || value.local_auto === true) &&
    typeof session?.remember === 'boolean' &&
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
      : user.role === 'admin') &&
    (value.entry === 'local' ||
      (!permissions.includes('host.manage') &&
        !permissions.includes('host.shutdown') &&
        !permissions.includes('host.update')))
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

export const opusType = 'application/vnd.curio.opus-v1';

export interface Transcript {
  text: string;
  timing?: { read_ms: number; decode_ms: number; queue_ms: number; worker_ms: number };
}

export interface SpeechModel {
  transport?: 'segments-v2';
  state: 'missing' | 'downloading' | 'ready' | 'failed';
  received: number;
  total: number;
}
export type SpeechAction = 'download' | 'cancel' | 'delete';

interface Options {
  audio?: ArrayBuffer;
  opus?: boolean;
  signal?: AbortSignal;
  library?: string;
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT';
  body?: object;
  status?: number;
  revision?: number;
  operation?: string;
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
      /^\/connection\/(?:[a-zA-Z0-9_-]+\/)?(?:check|connect|connections|api-key|local\/confirm)$/.test(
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
  if (body?.code === 'UPDATE_BUSY') {
    const reasons: Record<string, string> = {
      running: 'AI 正在生成回答，请等回答完成后再安装。',
      run_queued: 'AI 回答正在排队，请等回答完成或取消后再安装。',
      cancelling: '正在取消 AI 回答，请稍后安装。',
      title: '正在生成对话标题，请稍后安装。',
      summary: '正在准备对话上下文，请稍后安装。',
      followup: '正在处理排队的追问，请稍后安装。',
      cleanup: 'AI 会话正在收尾，请稍后安装。',
      reader: 'AI 正在读取文件，请稍后安装。',
      request: '工作区请求仍未结束，请稍后再安装。',
      approval: '还有审批待处理，请处理后再安装。',
      unsaved: '仍有未保存的内容或正在录音，请完成后再安装。',
      unresponsive: '其他页面未响应，请确认已保存后关闭闲置页面。',
      queued: '还有排队的问题，请处理后再安装。',
      terminal: '请先关闭运行中的终端。',
      transfer: '文件还在传输，请稍后安装。',
      maintenance: '工作区正在维护，请稍后安装。',
      other_instance: '请先停止使用同一安装目录的其他实例。',
    };
    const reason = body.details?.reasons?.[0];
    const branch = body.details?.branch_id;
    return new ApiError(response.status, {
      code: 'UPDATE_BUSY',
      message:
        typeof reason === 'string' && Object.hasOwn(reasons, reason)
          ? reasons[reason]
          : DEFAULT_ERROR_MESSAGES.UPDATE_BUSY,
      details: typeof branch === 'string' ? { branch_id: branch } : undefined,
      retryable: true,
    });
  }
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
    readonly endpoint?: MachineEndpoint,
  ) {
    if(endpoint) {
      checkedBase(endpoint.base);
      this.current = endpoint.session;
    }
  }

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
      ((permission === 'host.manage' ||
        permission === 'host.shutdown' ||
        permission === 'host.update') &&
        view.entry !== 'local') ||
      !(
        path === '/settings/public-domains' ||
        path === '/settings/tunnel-port' ||
        /^\/(?:admin|connection)\//.test(path)
      )
    )
      throw error('PERMISSION_DENIED', 403);
    const { method, body, revision, status, library } = options;
    return this.request(path, { method, body, revision, status, library });
  }

  clientUpdate<T>(suffix = '', body?: object, operation?: string): Promise<T> {
    const view = this.authenticated();
    if (
      view.entry !== 'local' ||
      view.user.role !== 'admin' ||
      !view.permissions.includes('host.update')
    )
      throw error('PERMISSION_DENIED', 403);
    return this.request<T>('/admin/client-update' + suffix, {
      method: !body ? 'GET' : suffix ? 'POST' : 'PATCH',
      body,
      operation,
      status: ['/install', '/download', '/check'].includes(suffix) ? 202 : 200,
    });
  }

  async shutdownHost(): Promise<{ status: 'stopping' }> {
    const result = await this.managementRequest<{ status: 'stopping' }>(
      'host.shutdown',
      '/admin/shutdown',
      { method: 'POST', body: {}, status: 202 },
    );
    if (result?.status !== 'stopping') throw error('SERVICE_UNAVAILABLE', 503, true);
    return result;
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
    const target=this.endpoint?.base;
    const run = async (retry: boolean): Promise<T> => {
      if (epoch !== this.lifetime || target!==this.endpoint?.base || (this.browser && !this.browser.ready())) stale();
      const view = this.authenticated();
      const headers = new Headers({ 'X-Session-Id': view.session.id });
      if (this.endpoint) {
        if (!this.endpoint.available.value) throw error('NETWORK_ERROR', 0);
        headers.set('X-Curio-View', this.endpoint.view);
        headers.set('X-Library-Id', this.endpoint.library);
      }
      if (method !== 'GET') headers.set('X-CSRF-Token', view.csrf_token);
      if (activity && !retry) headers.set('X-Curio-Activity', '1');
      try {
        const pending = operation(headers, epoch.signal);
        const result = await (__RUN_MODE__ === 'development' && method !== 'GET'
          ? trackWrite(pending, managedCommand)
          : pending);
        if (epoch !== this.lifetime || target!==this.endpoint?.base) stale();
        return result;
      } catch (reason) {
        if (epoch !== this.lifetime || target!==this.endpoint?.base) stale();
        if (reason instanceof ApiError) {
          if (reason.code === 'SESSION_INVALID') this.clear();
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
    if (options.audio)
      headers.set('Content-Type', options.opus ? opusType : 'application/octet-stream');
    else if (body !== undefined) headers.set('Content-Type', 'application/json');
    if (options.operation) headers.set('Idempotency-Key', options.operation);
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
      const response = await this.send((this.endpoint?.base ?? '/api/v1') + path, {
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
        (path === '/auth/setup' || path === '/admin/demo') && response.status === 202;
      const reused =
        status === 202 && response.status === 200 && path.startsWith('/admin/client-update/');
      if (response.status !== status && !provisioning && !reused)
        throw error('SERVICE_UNAVAILABLE', 503, true);
      const result = status === 204 ? undefined : await response.json();
      if (epoch !== this.lifetime) stale();
      if (abort.signal.aborted) throw error('NETWORK_ERROR', 0, true);
      if (
        status === 201 &&
        path === '/auth/setup' &&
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
        ((bootstrap && reason.code === 'PERMISSION_DENIED') || reason.code === 'SESSION_INVALID')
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
    if(this.endpoint) return this.endpoint.renew().then(() => this.authenticated());
    if (this.checking) return this.checking;
    const previous = this.current;
    const read = async () => {
      const view = await this.request<SessionView>('/auth/session', { bootstrap: true });
      if (this.current !== previous) stale();
      if (!isSessionView(view)) throw error('SERVICE_UNAVAILABLE', 503);
      if (view.state !== 'anonymous' || !view.local_auto) return view;
      // Never publish an intermediate login screen or carry over an old device header.
      const local = await this.exchange<Authenticated>(
        '/auth/local',
        { method: 'POST', body: {}, bootstrap: true },
        new Headers({ 'X-CSRF-Token': view.csrf_token }),
      );
      if (local?.state !== 'authenticated' || !local.local_auto)
        throw error('SERVICE_UNAVAILABLE', 503);
      return local;
    };
    // Serialize first visits across tabs before either one sets the anonymous cookie.
    const initial: Promise<SessionView> =
      !previous && localHttpOnly() && navigator.locks
        ? navigator.locks.request('curio.identity', read)
        : read();
    const pending = initial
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

  async setup(input: NewPassword) {
    this.anonymous();
    if (this.current?.entry !== 'local' || !this.current.setup_required)
      throw error('PERMISSION_DENIED', 403);
    return this.request<AccountResult>('/auth/setup', {
      method: 'POST',
      status: 201,
      body: passwordBody(input),
    });
  }

  async setLocalPassword(input: NewPassword) {
    const view = this.authenticated();
    if (!view.local_auto || !view.setup_required) throw error('PERMISSION_DENIED', 403);
    await this.request<AccountResult>('/auth/local/register', {
      method: 'POST',
      status: 201,
      body: passwordBody(input),
    });
    // An earlier background read may still report a missing password.
    if (this.checking) await this.checking;
    await this.check();
  }

  async login({ password, remember }: LoginRequest) {
    this.anonymous();
    return this.exclusive(() =>
      this.establish('login', { password: password.normalize('NFC'), remember }),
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

  private requireLocalSpeech() {
    if (this.endpoint || this.authenticated().entry !== 'local')
      throw error('PERMISSION_DENIED', 403);
  }

  async speechModel(action?: SpeechAction) {
    this.requireLocalSpeech();
    if (!action) return this.request<SpeechModel>('/speech/model');
    if (action === 'delete')
      return this.request<SpeechModel>('/speech/model', { method: 'DELETE' });
    return this.request<SpeechModel>('/speech/model/' + action, { method: 'POST', body: {} });
  }

  async transcribe(audio: ArrayBuffer, signal: AbortSignal, opus = false) {
    this.requireLocalSpeech();
    return this.request<Transcript>('/speech/transcribe', { method: 'POST', audio, signal, opus });
  }

  async sessions() {
    this.authenticated();
    return this.request<{ items: DeviceSession[] }>('/auth/sessions');
  }

  async apiKeys() {
    this.authenticated();
    return this.request<KeyPage>('/connection/api-keys');
  }

  async changeApiKey(harness: string, revision: number, body: KeyChange) {
    this.authenticated();
    return this.request<KeyState>('/connection/' + pathId(harness) + '/api-key', {
      method: 'POST',
      revision,
      body,
    });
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
