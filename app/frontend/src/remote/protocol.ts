import { generateUuid } from '@/lib/utils';
import type { Authenticated } from '@/types/auth';
import type { Activity } from './scope';

export const version = {
  wire_major: 1,
  wire_minor: 0,
  api_protocol_major: 1,
  api_protocol_minor: 0,
  app_version: __APP_VERSION__,
  features: ['projection_v1', 'machine_activity_v1', 'portal_mount_v1'],
};
export function validVersion(input: unknown): input is typeof version {
  if (!input || typeof input !== 'object') return false;
  const v = input as typeof version;
  return (
    v.wire_major === 1 &&
    Number.isSafeInteger(v.wire_minor) &&
    v.wire_minor >= 0 &&
    Number.isSafeInteger(v.api_protocol_major) &&
    v.api_protocol_major >= 1 &&
    Number.isSafeInteger(v.api_protocol_minor) &&
    v.api_protocol_minor >= 0 &&
    typeof v.app_version === 'string' &&
    v.app_version.length > 0 &&
    Array.isArray(v.features) &&
    v.features.every((f) => typeof f === 'string')
  );
}
export type Usage = {
  month: string;
  used_bytes: number;
  monthly_bytes: number;
  day?: string;
  today_bytes?: number;
  daily_bytes?: number;
  normal_bytes_per_second?: number;
  overage_bytes_per_second?: number;
  active: number;
  slots: number;
  waiting: number;
  overage: boolean;
  revision: number;
};
export type Account = {
  username: string;
  site_id: string;
  relay_account_id: string;
  login_id: string;
  expires_at: string;
  mode: string;
  usage?: Usage;
};
export type Login = Account & {
  csrf_token: string;
  target_machine_id?: string;
  context_id?: string;
};
export const pathLabels = { lan: '局域网直连', p2p: '公网 P2P 直连', relay: '加密中转' };
export type Policy = { lan: boolean; p2p: boolean; relay: boolean; auto_upgrade: boolean };
export type NodeState = {
  revision: number;
  origin: string;
  enabled: boolean;
  name: string;
  machine_id?: string;
  platform?: string;
  has_pin: boolean;
  account?: Account;
  allow_inbound: boolean;
  policy: Policy;
  status: string;
  inbound?: { link_id: string; name: string; mode: keyof typeof pathLabels; last_active_at: string }[];
};
export type Machine = {
  machine_id: string;
  name: string;
  platform: string;
  host_epoch?: string;
  version?: typeof version;
};
export type Link = {
  link_id: string;
  view_id: string;
  machine_id: string;
  host_epoch?: string;
  projection_id?: string;
  build_id?: string;
  state:
    'connecting' | 'waiting' | 'ready' | 'reconnecting' | 'offline' | 'incompatible' | 'closed';
  mode?: 'lan' | 'p2p' | 'relay';
  path_epoch?: number;
  probe_state?: 'idle' | 'probing' | 'recovering' | 'disabled';
  relay_allowed?: boolean;
  relay_release?: 'pending' | 'confirmed';
  direct_stats?: {
    attempts: number;
    first_direct: number;
    tx_bytes?: number;
    peer_tx_bytes?: number;
    peer_sampled_at?: string;
  };
  rtt_ms?: number;
  position?: number;
  peer_version?: typeof version;
  renderer?: 'client' | 'host';
  error?: string;
};
export type Info = {
  machine: Machine;
  library_id: string;
  user: Authenticated['user'];
  permissions: string[];
  activity?: Activity;
  features?: string[];
  management_revision: number;
};
export type Auth = { id: string; csrf: string; expires: string };

export const L = '/api/v1/remote',
  R = '/relay/v1';
export function idPath(id: string) {
  if (!id || !/^[a-zA-Z0-9_-]+$/.test(id)) throw new Error('连接信息已失效');
  return id;
}
const messages: Record<string, string> = {
  LOGIN_INVALID: '登录已失效，请重新登录。',
  USERNAME_TAKEN: '用户名已被使用，请换一个。',
  WIRE_INCOMPATIBLE: '请升级本机的远程连接组件。',
  SESSION_REVOKED: '此登录已结束。',
  ADMISSION_DENIED: '站点未允许接入，请核对凭据。',
  RELAY_SUSPENDED: '本站已暂停中转。',
  INBOUND_DISABLED: '目标电脑已关闭接入。',
  ACCESS_REVOKED: '此连接已结束。',
  HOST_UNAVAILABLE: '目标电脑暂时离线。',
  LINK_GONE: '此连接已结束。',
  CODE_EXPIRED: '跳转链接已失效，请直接登录。',
  REVISION_CONFLICT: '设置已更新，请核对后再操作。',
  PROJECTION_INCOMPATIBLE: '目标页面暂不兼容，请升级 Curio。',
  RATE_LIMITED: '操作频繁，请稍候。',
  INVITE_INVALID: '邀请码无效或使用次数已用完。',
};
export class RemoteError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
  ) {
    super(
      messages[code] ??
        (status === 401
          ? '请核对登录凭据。'
          : status === 403
            ? '没有权限执行该操作。'
            : '当前操作未完成，请检查连接。'),
    );
  }
}
export async function exchange<T>(
  base: string,
  path: string,
  auth?: Auth,
  method = 'GET',
  body?: unknown,
  headers: Record<string, string> = {},
  signal?: AbortSignal,
): Promise<T> {
  const out = new Headers(headers);
  if (auth) {
    out.set('X-Session-Id', auth.id);
    if (method !== 'GET') out.set('X-CSRF-Token', auth.csrf);
  }
  if (body !== undefined) out.set('Content-Type', 'application/json');
  const abort = new AbortController();
  if (signal?.aborted) throw new DOMException('', 'AbortError');
  const cancel = () => abort.abort();
  signal?.addEventListener('abort', cancel, { once: true });
  const clock = setTimeout(cancel, 30000);
  try {
    const response = await fetch(base + path, {
      method,
      headers: out,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: abort.signal,
      mode: 'same-origin',
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      referrerPolicy: method === 'GET' ? 'no-referrer' : 'strict-origin',
    });
    if (response.status === 204) return undefined as T;
    const result = await response.json().catch(() => null);
    if (!response.ok || !result) throw new RemoteError(response.status, result?.code ?? '');
    return result;
  } finally {
    clearTimeout(clock);
    signal?.removeEventListener('abort', cancel);
  }
}
export function reason(error: unknown) {
  return error instanceof RemoteError ? error.message : '无法连接，请检查站点地址和网络。';
}

export class Gateway {
  readonly view = generateUuid();
  readonly lifetime = new AbortController();
  constructor(
    readonly base: string,
    readonly auth: Auth,
    readonly account: Account,
    readonly scope: (string | null)[],
  ) {
    if (
      !auth.id ||
      !auth.csrf ||
      !account.login_id ||
      !account.site_id ||
      !account.relay_account_id
    )
      throw new Error('登录信息无效');
  }
  call<T>(path: string, method = 'GET', body?: unknown, headers: Record<string, string> = {}) {
    return exchange<T>(
      this.base,
      path,
      this.auth,
      method,
      body,
      { 'X-Curio-View': this.view, ...headers },
      this.lifetime.signal,
    );
  }
  async release(id: string) {
    await this.call('/links/' + idPath(id), 'DELETE').catch(() => {});
  }
  events(receive: (name: string, data: unknown) => void, failed: () => void) {
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(scheme + '//' + location.host + this.base + '/events');
    socket.onopen = () =>
      socket.send(
        JSON.stringify({
          type: 'auth',
          session_id: this.auth.id,
          csrf_token: this.auth.csrf,
          view_id: this.view,
        }),
      );
    let revision: number | undefined;
    socket.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.type !== 'snapshot' && revision !== undefined && msg.revision !== revision + 1) {
          socket.close();
          return;
        }
        revision = msg.revision;
        receive(msg.type, msg.data);
      } catch {
        socket.close();
      }
    };
    socket.onclose = () => {
      if (!this.lifetime.signal.aborted) failed();
    };
    this.lifetime.signal.addEventListener('abort', () => socket.close(), { once: true });
    return socket;
  }
}
