import { mockSlice } from './accountHarness';
import { callbackForm, formFor, isAdapter } from '@/lib/personal';
import forms from '@/lib/harnessIndex.json';
import type { Endpoint } from '@/types/auth';
import type {
  PersonalPage,
  PersonalConnection,
  LoginTransaction,
  ConnectionModel,
} from '@/types/api';

export function mockPage(harness: string, enabled: boolean): PersonalPage {
  return {
    harness_id: harness,
    enabled,
    revision: 1,
    connections: [],
    global_enabled: enabled,
    login: null,
    login_supported: false,
    key_supported: false,
    reader_ready: false,
    providers: {},
    reason: null,
  };
}
const fault = (code: string, status = 403) => Response.json({ code }, { status });
const absent = () => fault('NOT_FOUND', 404);
const invalid = () => fault('VALIDATION_ERROR', 422);
const conflict = () => fault('REVISION_CONFLICT', 409);
const blocked = () => fault('PERMISSION_DENIED');
function loginUrl(id: string) {
  if (!isAdapter(id)) return null;
  const { flow, login } = forms[id];
  if (flow !== 'callback') return login;
  return (
    login +
    '?state=synthetic&code_challenge_method=S256&code_challenge=' +
    'x'.repeat(43) +
    '&redirect_uri=' +
    encodeURIComponent(callbackForm(id)!.redirect)
  );
}

interface Request {
  path: string;
  method: string;
  params: URLSearchParams;
  headers: Headers;
  payload: Record<string, unknown>;
  time: number;
  session: string;
  local: boolean;
  host: boolean;
  endpoints: Endpoint[];
}

// In-memory tests only. Synthetic subscriptions complete on an explicit
// status check. Neither the request nor any supplied key or code is retained.
export class MockConnections {
  private previousDevice = new WeakSet<PersonalPage>();
  private logins = new Map<
    string,
    {
      session: string;
      page: PersonalPage;
      login: LoginTransaction;
      revision: number;
      item: PersonalConnection;
      replace?: PersonalConnection;
    }
  >();

  invalidate(harness: string) {
    for (const [id, record] of this.logins)
      if (record.page.harness_id === harness) this.logins.delete(id);
  }

  handle(
    page: PersonalPage,
    {
      path,
      method,
      params,
      headers,
      payload,
      time,
      session,
      local,
      host,
      endpoints,
    }: Request,
  ) {
    const h = page.harness_id,
      base = '/' + h;
    const route = path.startsWith(base) ? path.slice(base.length) : path;
    const { flow } = formFor(h);
    const available = () => page.enabled;
    const result = (login: LoginTransaction | null = null) =>
      Response.json({
        ...page,
        connections: page.connections.map((c) =>
          headers.get('X-Model-Catalog') === 'paged'
            ? { ...c, ...mockSlice(c.models, c.id + ':' + c.revision) }
            : c,
        ),
        login,
        global_enabled: page.enabled,
        reason: page.enabled ? null : 'PERSONAL_DISABLED',
        providers: available() && flow === 'provider' ? { openai: 'OpenAI' } : {},
        login_supported: available() && (flow !== 'confirm' || local),
        key_supported: available(),
        local_supported: available() && host,
        reader_ready: available() && (flow === 'callback' || flow === 'confirm'),
      });
    const match = (target: { revision: number }) =>
      headers.get('if-match') === '"' + target.revision + '"';
    if (
      'base_url' in payload &&
      (payload.kind !== 'custom' || !['/connect', '/connections'].includes(route) ||
        typeof payload.base_url !== 'string' || !payload.base_url.startsWith('https://') ||
        'endpoint_id' in payload)
    ) return invalid();
    if (['lan_enabled', 'remote_allowed', 'owner_id'].some((key) => key in payload))
      return invalid();
    // Simulate an occupied port. The offline mock never launches a real OAuth grant.
    if (
      'prefer_browser' in payload &&
      (route !== '/login/start' || flow !== 'device' || typeof payload.prefer_browser !== 'boolean')
    )
      return invalid();
    if (method === 'POST' && route === '/local/preview')
      return available() && host ? Response.json({ revision: page.revision, items: [] }) : blocked();
    if (method === 'POST' && (route === '/local/target' || route === '/local/confirm'))
      return available() && host ? absent() : blocked();
    const loginId = params.get('login_id') ?? payload.login_id;
    if (loginId) {
      const record = this.logins.get(String(loginId));
      if (!record || record.session !== session || record.page !== page) return absent();
      const { login, item, replace } = record;
      if (
        !available() ||
        time >= Date.parse(login.expires_at) ||
        page.revision !== record.revision
      ) {
        this.logins.delete(login.login_id);
        return conflict();
      }
      if (
        (method === 'DELETE' && route === '/login') ||
        (method === 'POST' && route === '/login/cancel')
      ) {
        this.logins.delete(login.login_id);
        return result();
      }
      const poll = (!route && method === 'GET') || (route === '/login/status' && method === 'POST');
      if (poll && flow === 'confirm')
        return result({ ...login, state: 'ready', masked_identity: 'm***' });
      if (poll && flow === 'callback') return result(login);
      if (
        !poll &&
        (method !== 'POST' || route !== '/login/complete' || (flow === 'callback' && !payload.code))
      )
        return invalid();
      this.logins.delete(login.login_id);
      if (replace) page.connections = page.connections.filter((c) => c !== replace);
      page.connections.push(item);
      page.revision++;
      return result({ ...login, state: 'complete', url: null, device_code: null });
    }
    if (!route && method === 'GET') return result();
    if (method === 'PATCH' && route === '/activation') {
      if (Object.keys(payload).length !== 1 || typeof payload.enabled !== 'boolean')
        return invalid();
      if (!match(page)) return conflict();
      if (page.enabled !== payload.enabled) {
        page.enabled = payload.enabled;
        page.revision++;
      }
      return result();
    }
    if (route === '/logout' && page.connections.length > 1) return conflict();
    const [, group, id, operation] = route.split('/');
    const target =
      route === '/logout'
        ? page.connections[0]
        : group === 'connections' && id
          ? page.connections.find((c) => c.id === id)
          : undefined;
    const remove = method === 'DELETE' || route === '/logout';
    if (!available() && !remove) return blocked();
    if (method === 'POST' && route === '/check') return result();
    if (method === 'POST' && route === '/models/query') {
      const c = page.connections.find((c) => c.id === payload.connection_id);
      if (!c) return absent();
      return Response.json(mockSlice(c.models, c.id + ':' + c.revision, payload));
    }
    if (method === 'POST' && route === '/models/verify') {
      if (!page.connections.some(match) || !payload.confirmed) return invalid();
      return Response.json({
        text: true,
        read: payload.read,
        search: payload.search,
        read_search: payload.search && payload.read,
      });
    }
    if (remove || (group === 'connections' && id)) {
      if (!target) return absent();
      if (!match(target)) return conflict();
      if (remove) {
        if (flow === 'device') this.previousDevice.add(page);
        page.connections = page.connections.filter((c) => c !== target);
      } else if (operation === 'efforts' && method === 'PATCH') {
        if (!payload.model) return invalid();
      } else if (
        method === 'PATCH' &&
        typeof payload.enabled === 'boolean' &&
        (flow !== 'provider' || operation === 'activation')
      )
        target.enabled = payload.enabled;
      else if (method === 'PATCH' && typeof payload.alias === 'string' && flow !== 'provider')
        target.alias = payload.alias;
      else if (method === 'PATCH' && Array.isArray(payload.models) && flow === 'confirm')
        target.models = payload.models;
      else if (method === 'PATCH' && payload.model_changes && flow === 'confirm') {
        const change = payload.model_changes as { upsert: ConnectionModel[]; remove: string[] };
        const rows = new Map(target.models.map((m) => [m.id, m]));
        for (const id of change.remove) rows.delete(id);
        for (const m of change.upsert) rows.set(m.id, m);
        if (!rows.size) return invalid();
        target.models = [...rows.values()];
      } else return invalid();
      target.revision = flow === 'device' ? page.revision + 1 : target.revision + 1;
      page.revision++;
      return result();
    }
    const login = route === '/login' || route === '/login/start';
    if (method !== 'POST' || (!login && !['/connect', '/connections'].includes(route)))
      return absent();
    if (login && flow === 'confirm' && !local) return blocked();
    const replace = page.connections.find((c) => c.id === payload.replace_id);
    if (payload.replace_id && !replace) return absent();
    if (!match(replace ?? page)) return conflict();
    if (flow === 'device') {
      if (!login && (route !== '/connections' || !payload.key)) return invalid();
    }
    if (
      payload.kind === 'custom' &&
      !payload.base_url &&
      !endpoints.some((e) => e.id === payload.endpoint_id && e.harness_id === h)
    )
      return blocked();
    const custom = flow === 'provider' && payload.kind === 'custom';
    const retain =
      custom &&
      replace?.kind === 'custom' &&
      (payload.base_url
        ? replace.base_url === payload.base_url
        : replace.endpoint_id === payload.endpoint_id) &&
      replace.models[0]?.id === payload.model_id;
    const item: PersonalConnection = {
      id: crypto.randomUUID(),
      revision:
        flow === 'device' && (page.connections.length || this.previousDevice.has(page)) ? page.revision + 1 : 1,
      alias: String(payload.alias ?? h),
      provider: flow === 'device' ? 'openai' : String(payload.provider ?? h),
      kind:
        flow === 'device'
          ? h
          : String(
              payload.kind ??
                (login
                  ? (callbackForm(h)?.loginKind ?? 'account')
                  : (callbackForm(h)?.keyKind ?? 'api_key')),
            ),
      method: login ? 'oauth' : payload.key ? 'api_key' : 'anonymous',
      enabled: true,
      remote_allowed: true,
      needs_reauth: false,
      pending_approval: false,
      verified: false,
      error: null,
      balance: null,
      protocol: (payload.protocol as PersonalConnection['protocol']) ?? null,
      models: custom
        ? retain && replace
          ? replace.models
          : [{ id: String(payload.model_id) }]
        : Array.isArray(payload.models)
          ? (payload.models as ConnectionModel[])
          : [],
      masked_identity: null,
      base_url: typeof payload.base_url === 'string' ? payload.base_url : undefined,
      endpoint_id: payload.base_url ? crypto.randomUUID() :
        typeof payload.endpoint_id === 'string' ? payload.endpoint_id : null,
    };
    if (login) {
      const tx: LoginTransaction = {
        login_id: crypto.randomUUID(),
        state: 'pending',
        failure_reason: null,
        expires_at: new Date(time + 300000).toISOString(),
        url: loginUrl(h),
        device_code: flow === 'device' ? 'DEMO' : null,
        masked_identity: null,
      };
      this.logins.set(tx.login_id, {
        session,
        page,
        login: tx,
        revision: page.revision,
        item,
        replace,
      });
      return result(tx);
    }
    if (replace) page.connections = page.connections.filter((c) => c !== replace);
    page.connections.push(item);
    page.revision++;
    return result();
  }
}
