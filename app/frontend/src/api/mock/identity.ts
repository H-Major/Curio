import type { KeyPage } from '@/types/apiKeys';
import { passwordError, passwordMinimum } from '@/lib/authForms';
import { mockAdminDemo } from './experience';
import { mockHarnessIds } from './accountHarness';
import { opusType, type IdentityFetch } from '../auth';
import { mockPage, MockConnections } from './personal';
import type { ApiErrorCode, PersonalPage } from '@/types/api';
import type {
  AuditRecord,
  Authenticated,
  DeviceSession,
  Endpoint,
  NativeListing,
  Permission,
  Policy,
  SessionContext,
  SessionView,
} from '@/types/auth';
import { isPublicDomain, maxPublicDomains } from '@/lib/publicDomains';

const minute = 60_000;
const day = 1440 * minute;
const id = () => crypto.randomUUID();
const stamp = (time: number) => new Date(time).toISOString();
const ok = (body: unknown, status = 200) => Response.json(body, { status });
const done = () => new Response(null, { status: 204 });
const denied = (code: ApiErrorCode = 'PERMISSION_DENIED', status = 403) =>
  ok({ code, message: '', retryable: false }, status);
const conflict = () => denied('STATE_CONFLICT', 409);
const absent = () => denied('NOT_FOUND', 404);

interface Session {
  owner: Authenticated['user'];
  csrf: string;
  details: Authenticated['session'];
  device: Omit<DeviceSession, 'current'>;
}

function page<T>(url: URL, values: T[]) {
  const start = Number(url.searchParams.get('cursor') || 0);
  const end = start + Number(url.searchParams.get('limit') || 30);
  return ok({
    items: values.slice(start, end),
    next_cursor: end < values.length ? String(end) : null,
  });
}

// No persistence, no real requests, no production credentials. These comparisons are only
// for synthetic test fixtures, not a browser implementation of the application's password hash.
async function fixtureTag(value: string) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value));
  return Array.from(new Uint8Array(bytes)).join('.');
}

export class MockIdentityServer {
  speechInstalled = false;
  private installed = new Set<string>();
  private native = { enabled: true, revision: 1 };
  private nativeListings = new Map<string, NativeListing>();
  private administrator?: Authenticated['user'];
  private acceptanceJobs = new Map<string, { id: string; items: { harness_id: string }[] }>();
  private keys: KeyPage = {
    providers: [
      {
        id: 'deepseek',
        name: 'DeepSeek',
        url: 'https://deepseek.invalid',
        targets: ['opencode', 'dsh'],
      },
      {
        id: 'openai',
        name: 'OpenAI',
        url: 'https://openai.invalid',
        targets: ['codex', 'opencode', 'dsh'],
      },
    ],
    harnesses: Object.fromEntries(
      mockHarnessIds.map((h) => [h, { revision: 1, reason: null, entries: [] }]),
    ),
  };
  private connections = new MockConnections();
  private personal = new Map<string, PersonalPage[]>();
  private password?: string;
  private sessions = new Map<string, Session>();
  private events: AuditRecord[] = [];
  private domains: string[] = [];
  private tunnelPort: number | null = null;
  private endpoints: Endpoint[] = [];
  private isPublic = false;
  private policy: Policy = {
    revision: 1,
    demo_enabled: false,
    harnesses: mockHarnessIds.map((harness_id) => ({
      harness_id,
      enabled: true,
    })),
  };

  constructor(
    private readonly now: () => number = Date.now,
    private readonly adminId = id(),
  ) {}

  private createOwner() {
    const user = { id: this.adminId, email: '', role: 'admin' as const };
    this.administrator = user;
    this.personal.set(
      user.id,
      this.policy.harnesses.map(({ harness_id, enabled }) => mockPage(harness_id, enabled)),
    );
    return user;
  }

  private expire(time: number) {
    for (const [key, { details }] of this.sessions) {
      if (
        Math.min(Date.parse(details.idle_expires_at), Date.parse(details.absolute_expires_at)) <=
        time
      )
        this.sessions.delete(key);
    }
  }

  private sessionView(
    entry: SessionContext['entry'],
    csrf: string,
    localAuto: boolean,
    session?: Session,
  ): SessionView {
    const base: SessionContext = {
      entry,
      csrf_token: session?.csrf ?? csrf,
      user_access_enabled: false,
      ...(localAuto
        ? { setup_required: !!session && !this.password, local_auto: true as const }
        : entry === 'local'
          ? { setup_required: !this.password }
          : {}),
    };
    if (!session) return { ...base, state: 'anonymous' };
    if (Date.parse(session.details.access_expires_at) <= this.now())
      return { ...base, state: 'refresh_required', session: { id: session.details.id } };
    const { id, email, role } = session.owner;
    const permissions: Permission[] = ['workspace'];
    if (role === 'admin') {
      permissions.push('demo.manage', 'policy.manage', 'harness.manage', 'audit.read');
      if (entry === 'local') permissions.push('host.manage');
    }
    return {
      ...base,
      state: 'authenticated',
      user: { id, email, role },
      session: session.details,
      permissions,
    };
  }

  private record(event: string, actor_id: string | null, target_id: string | null = null) {
    this.events.unshift({
      id: id(),
      created_at: stamp(this.now()),
      event,
      result: 'ok',
      actor_id,
      target_id,
      request_id: id(),
    });
  }

  // Share the returned function between tabs for one cookie jar. Separate calls make devices.
  browser(entry: SessionContext['entry'] = 'local', http = false): IdentityFetch {
    const localAuto = entry === 'local' && http;
    let sessionId: string = '';
    let csrf: string = id();
    return async (path, init) => {
      const url = new URL(path, 'https://fixture.invalid');
      const route = url.pathname.slice('/api/v1'.length);
      const method = init.method ?? 'GET';
      const headers = new Headers(init.headers);
      const write = method !== 'GET';
      const audio =
        route === '/speech/transcribe' &&
        method === 'POST' &&
        ['application/octet-stream', opusType].includes(headers.get('Content-Type') ?? '') &&
        init.body instanceof ArrayBuffer;
      const payload = audio ? {} : JSON.parse(String(init.body ?? '{}'));
      const pwd = payload.password && (await fixtureTag(payload.password));
      const time = this.now();
      const now = stamp(time);
      this.expire(time);
      const session = this.sessions.get(sessionId);
      const view = () => this.sessionView(entry, csrf, localAuto, this.sessions.get(sessionId));
      if (entry === 'public' && !this.isPublic) return denied();
      if (!write && route === '/auth/session') return ok(view());
      if (headers.get('X-Session-Id') !== (session?.details.id ?? null))
        return denied('SESSION_INVALID', 401);
      if (write && headers.get('X-CSRF-Token') !== (session?.csrf ?? csrf))
        return denied('CSRF_INVALID');
      if (init.body && !audio && headers.get('Content-Type') !== 'application/json')
        return denied('VALIDATION_ERROR', 422);
      if (method === 'POST' && route === '/auth/logout') {
        this.sessions.delete(sessionId);
        csrf = id();
        return done();
      }
      if (!session) {
        if (method !== 'POST') return denied('SESSION_INVALID', 401);
        const auto = route === '/auth/local';
        if ((auto && !localAuto) || (localAuto && route === '/auth/login')) return denied();
        if (auto || route === '/auth/login') {
          if (auto && !this.administrator) this.createOwner();
          const user = this.administrator;
          if (!user || (!auto && (!this.password || this.password !== pwd)))
            return denied('LOGIN_FAILED', 401);
          const remember = auto || payload.remember;
          sessionId = id();
          const absolute_expires_at = stamp(time + (remember ? 90 * day : day / 2));
          this.sessions.set(sessionId, {
            owner: user,
            csrf: id(),
            details: {
              id: sessionId,
              remember,
              access_expires_at: stamp(time + 15 * minute),
              idle_expires_at: stamp(time + (remember ? 14 * day : 30 * minute)),
              absolute_expires_at,
              reauth_until: stamp(time + 5 * minute),
            },
            device: {
              entry,
              id: sessionId,
              device: '浏览器',
              created_at: now,
              last_active_at: now,
              absolute_expires_at,
            },
          });
          csrf = id();
          this.record('login', user.id);
          return ok(view());
        }
        if (route !== '/auth/setup') return absent();
        if (
          !pwd ||
          payload.password !== payload.password_confirm ||
          passwordError(payload.password)
        )
          return denied('VALIDATION_ERROR', 422);
        if (entry !== 'local' || localAuto || this.password) return denied('SETUP_FAILED', 422);
        const newUser = this.administrator ?? this.createOwner();
        this.password = pwd;
        this.record('setup', null, newUser.id);
        return ok({ state: 'active' }, 201);
      }

      const owner = session.owner;
      const details = session.details;
      if (headers.get('X-Curio-Activity') === '1') {
        session.device.last_active_at = now;
        details.idle_expires_at = stamp(
          Math.min(
            Date.parse(details.absolute_expires_at),
            time + (details.remember ? 14 * day : 30 * minute),
          ),
        );
      }
      if (route === '/auth/refresh' && method === 'POST') {
        details.access_expires_at = stamp(
          Math.min(time + 15 * minute, Date.parse(details.absolute_expires_at)),
        );
        return ok(view());
      }
      if (view().state !== 'authenticated') return denied('ACCESS_EXPIRED', 401);
      if (route === '/auth/local/register' && method === 'POST') {
        if (!localAuto || this.password) return denied('SETUP_FAILED', 422);
        if (
          !pwd ||
          passwordError(payload.password) ||
          payload.password !== payload.password_confirm
        )
          return denied('VALIDATION_ERROR', 422);
        this.password = pwd;
        return ok({ state: 'active' }, 201);
      }
      if (route.startsWith('/speech/')) {
        if (entry !== 'local') return denied();
        if (audio) return this.speechInstalled ? ok({ text: '模拟语音输入。' }) : conflict();
        if (write && owner.role !== 'admin') return denied();
        if (method === 'POST' && route === '/speech/model/download') this.speechInstalled = true;
        else if (method === 'DELETE' && route === '/speech/model') this.speechInstalled = false;
        else if (
          !(method === 'GET' && route === '/speech/model') &&
          !(method === 'POST' && route === '/speech/model/cancel')
        )
          return absent();
        const total = 241877259;
        return ok({
          transport: 'segments-v2',
          state: this.speechInstalled ? 'ready' : 'missing',
          total,
          received: this.speechInstalled ? total : 0,
        });
      }
      if (route === '/connection/api-keys' && method === 'GET')
        return owner.role === 'admin' ? ok(this.keys) : denied();
      const targetKey = /^\/connection\/([^/]+)\/api-key$/.exec(route)?.[1];
      if (targetKey && method === 'POST') {
        if (owner.role !== 'admin') return denied();
        const { key, provider, source, replace_id, remove_id, custom } = payload;
        const state = this.keys.harnesses[targetKey];
        if (custom) {
          if (
            provider !== 'custom' || !key || source || replace_id || remove_id ||
            !['opencode', 'dsh'].includes(targetKey) ||
            !['openai_chat', 'anthropic_messages'].includes(custom.protocol) ||
            (targetKey === 'opencode' && custom.protocol !== 'openai_chat') ||
            !custom.base_url?.startsWith('https://')
          ) return denied('VALIDATION_ERROR', 422);
        } else if (!this.keys.providers.some((p) => p.id === provider && p.targets.includes(targetKey)))
          return absent();
        const old = state.entries.find((e) => e.id === (replace_id || remove_id));
        if ((replace_id || remove_id) && old?.provider !== provider) return absent();
        if (headers.get('If-Match') !== JSON.stringify(String(old?.revision ?? state.revision)))
          return conflict();
        if (!remove_id) {
          const prior =
            source &&
            this.keys.harnesses[source.harness]?.entries.find(
              (e) => e.id === source.id && e.provider === provider,
            );
          if (!prior && !key) return denied();
          const destination = custom ? [provider, custom.protocol, custom.base_url] : [provider];
          const group = prior?.group ?? (await fixtureTag(JSON.stringify([...destination, key])));
          if (state.entries.some((e) => e.group === group)) return ok(state);
          state.entries.push({
            id: id(),
            group,
            provider,
            revision: 1,
            enabled: true,
            alias: custom ? '自定义服务' : provider, origin: null, shareable: !custom,
            base_url: custom?.base_url,
            suffix: prior?.suffix ?? (key.length >= 12 ? key.slice(-4) : ''),
          });
        }
        state.entries = state.entries.filter((e) => e !== old);
        state.revision++;
        return ok(state);
      }
      if (route === '/connection/endpoints' && method === 'GET')
        return ok({ items: this.endpoints });
      const install = /^\/connection\/([^/]+)\/install$/.exec(route)?.[1];
      if (install && method === 'POST') {
        if (owner.role !== 'admin') return denied();
        if (!mockHarnessIds.includes(install)) return absent();
        if (payload.channel !== 'latest' || Object.keys(payload).length !== 1)
          return denied('VALIDATION_ERROR', 422);
        this.installed.add(install);
      }
      if (owner.role === 'admin' && (install || /^\/connection\/[^/]+\/versions(\/check)?$/.test(route))) {
        const h = route.split('/')[2];
        if (!mockHarnessIds.includes(h)) return absent();
        const installed = this.installed.has(h);
        const job = [...this.acceptanceJobs.values()]
          .reverse()
          .find((job) => job.items.some((i) => i.harness_id === h));
        return ok({
          current: installed ? { [h === 'codex' ? 'cli' : h]: { version: '1.0.0', managed: true } } : {},
          latest_install: !installed,
          recommended: {},
          previous: {},
          components: installed && h === 'codex'
            ? ['cli', 'adapter'].map((key) => ({ id: key, version: '1.0.0', source: 'managed' }))
            : [],
          busy: false,
          installation: { stage: 'idle', task_id: null },
          install_reason: installed ? null : 'no_approved_package',
          readiness: installed ? 'ready' : 'not_selected',
          qualification: {
            repository_sync: false,
            paired: h === 'codex',
            components:
              h === 'codex'
                ? [
                    {
                      id: 'cli',
                      label: 'Codex CLI',
                      current_version: null,
                      min_version: '0.178.0',
                      max_version: '0.179.0',
                    },
                    {
                      id: 'adapter',
                      label: 'Codex ACP',
                      current_version: null,
                      min_version: '2.14.1',
                      max_version: '2.17.0',
                    },
                  ]
                : [],
            adapter_version: null,
            current_version: null,
            min_version: null,
            max_version: null,
            execution_id: null,
            reason: 'unqualified',
            sources: [],
            actions: ['detect'],
            job_id: job?.id ?? null,
            active_job_ids: [],
            resume_required: false,
          },
        });
      }
      const nativeHarness = /^\/connection\/([\w-]+)\/native(?:\/refresh)?$/.exec(route)?.[1];
      if (route === '/connection/native' || nativeHarness) {
        if (owner.role !== 'admin') return denied();
        if (route === '/connection/native') {
          if (method === 'GET') return ok(this.native);
          if (
            method !== 'PATCH' ||
            headers.get('If-Match') !== JSON.stringify(String(this.native.revision))
          )
            return conflict();
          this.native = { enabled: payload.enabled, revision: this.native.revision + 1 };
          this.nativeListings.clear();
          return ok(this.native);
        }
        if (!nativeHarness || !mockHarnessIds.includes(nativeHarness)) return absent();
        if (method === 'GET' && !route.endsWith('/refresh'))
          return ok({ mode: this.native, listing: this.nativeListings.get(nativeHarness) ?? null });
        if (!this.native.enabled) return denied();
        const listing: NativeListing = {
          items: [],
          program_changed: false,
          unsupported: 0,
          components: [],
          approval: null,
        };
        this.nativeListings.set(nativeHarness, listing);
        return ok(listing);
      }
      if (route.startsWith('/connection/')) {
        const harness = route.split('/')[2];
        const page = this.personal.get(owner.id)?.find((item) => item.harness_id === harness);
        if (!page) return absent();
        const before = page.enabled;
        const result = this.connections.handle(page, {
          path: route.slice('/connection'.length),
          method,
          payload,
          headers,
          params: url.searchParams,
          endpoints: this.endpoints,
          session: sessionId,
          time,
          local: entry === 'local',
          host: entry === 'local' && owner.role === 'admin',
        });
        if (page.enabled !== before) {
          const row = this.policy.harnesses.find((item) => item.harness_id === harness);
          if (row) row.enabled = page.enabled;
          this.policy.revision++;
          if (!page.enabled) this.connections.invalidate(harness);
          this.record(page.enabled ? 'personal.enable' : 'personal.disable', owner.id);
        }
        return result;
      }
      if (route === '/auth/reauth' && method === 'POST') {
        if (this.password !== pwd) return denied('LOGIN_FAILED', 401);
        details.reauth_until = stamp(time + 5 * minute);
        return ok(view());
      }
      if (route === '/auth/password' && method === 'POST') {
        if (
          localAuto &&
          (!this.password ||
            !payload.current_password ||
            (await fixtureTag(payload.current_password)) !== this.password)
        )
          return denied('LOGIN_FAILED', 401);
        if (
          !pwd ||
          payload.password !== payload.password_confirm ||
          Array.from(payload.password).length < passwordMinimum ||
          Array.from(payload.password).length > 128
        )
          return denied('VALIDATION_ERROR', 422);
        this.password = pwd;
        this.sessions.clear();
        this.record('password', owner.id);
        return done();
      }
      if (!write && route === '/auth/sessions')
        return ok({
          items: [...this.sessions.values()]
            .filter((s) => s.owner === owner)
            .map((s) => ({ ...s.device, current: s === session })),
        });
      if (method === 'DELETE' && route.startsWith('/auth/sessions/')) {
        const target = route.split('/')[3];
        if (this.sessions.get(target)?.owner !== owner) return absent();
        this.sessions.delete(target);
        return done();
      }
      if (route === '/auth/logout-all' && method === 'POST') {
        this.sessions.clear();
        this.record('logout-all', owner.id);
        return done();
      }
      if (owner.role !== 'admin') return denied();
      if (/^\/admin\/harnesses\/[^/]+\/program(\/check)?$/.test(route))
        return ok({
          platform: 'mock',
          path: '',
          adapter_path: '',
          candidates: [],
          download_source: 'auto',
          error: null,
          runtime_available: null,
        });
      if (route.startsWith('/admin/harness-qualifications/')) {
        const [, , , resource, target] = route.split('/');
        if (resource === 'components' && target === 'check' && method === 'POST') {
          if (payload.harness_id !== 'codex' || !['cli', 'adapter'].includes(payload.component_id))
            return denied('VALIDATION_ERROR', 422);
          return ok({
            local_version: null,
            latest_version: payload.component_id === 'cli' ? '0.179.0' : '2.14.1',
            update_available: null,
            errors: [],
          });
        }
        if (resource === 'compare') return denied('MODEL_UNAVAILABLE', 503);
        if (resource === 'environment')
          return ok(
            { state: 'unsupported', machine: null, arch: 'mock', missing: [], actions: [] },
            write ? 202 : 200,
          );
        if (resource === 'publications') return page(url, []);
        if (resource === 'catalogs')
          return ok({ sources: [], selected: [], project_available: false });
        if (resource === 'jobs') {
          if (!write)
            return target
              ? this.acceptanceJobs.has(target)
                ? ok(this.acceptanceJobs.get(target))
                : absent()
              : page(url, [...this.acceptanceJobs.values()]);
          const ids: string[] =
            payload.targets === 'all'
              ? mockHarnessIds
              : Array.isArray(payload.targets)
                ? payload.targets.map((t: { harness_id: string }) => t.harness_id)
                : [];
          if (!ids.length || !ids.every((h) => mockHarnessIds.includes(h)))
            return denied('VALIDATION_ERROR', 422);
          const job = {
            id: id(),
            revision: 1,
            state: 'finished',
            created_at: Date.now() / 1000,
            items: ids.map((harness_id) => ({
              id: id(),
              harness_id,
              stage: 'blocked',
              reason: 'unsupported',
              progress: { completed: 0, total: 6 },
              report_id: null,
              actions: [],
              candidates: [],
            })),
          };
          this.acceptanceJobs.set(job.id, job);
          return ok(job, 202);
        }
        return absent();
      }
      const response = this.admin(owner, entry, url, route, method, headers, payload);
      if (response.ok && write) this.record(method + ' ' + route.split('/')[2], owner.id);
      return response;
    };
  }

  private admin(
    owner: Authenticated['user'],
    entry: SessionContext['entry'],
    url: URL,
    route: string,
    method: string,
    headers: Headers,
    body: Record<string, unknown>,
  ): Response {
    const validRevision = (revision: number) => headers.get('If-Match') === '"' + revision + '"';
    const stale = () => denied('REVISION_CONFLICT', 409);
    const [, , group, target] = route.split('/');
    const policy = this.policy;
    if (group === 'demo') return mockAdminDemo(route, method, headers, body, policy);
    if (group === 'audit') return page(url, this.events);
    if (
      group === 'network' ||
      group === 'endpoints' ||
      group === 'public-domains' ||
      group === 'tunnel-port'
    ) {
      if (entry !== 'local') return denied();
      if (group === 'tunnel-port') {
        if (method === 'PUT') {
          if (body.previous !== this.tunnelPort) return denied('TUNNEL_PORT_CHANGED', 409);
          const next = body.port;
          if (next !== null && (typeof next !== 'number' || !Number.isInteger(next) || next < 1 || next > 65535))
            return denied('VALIDATION_ERROR', 422);
          if (next === 8000) return denied('TUNNEL_PORT_CONFLICT', 409);
          this.tunnelPort = next;
          if (next === null) this.setPublic(false);
        }
        return ok({
          port: this.tunnelPort,
          saved_port: this.tunnelPort,
          active_port: null,
          tunnel_active: true,
          env_override: false,
          local_port: 8000,
          restart_required: this.tunnelPort !== null,
        });
      }
      if (group === 'public-domains') {
        if (method === 'PUT') {
          if (JSON.stringify(this.domains) !== JSON.stringify(body.previous))
            return denied('PUBLIC_DOMAINS_CHANGED', 409);
          const next = body.domains;
          if (
            !Array.isArray(next) ||
            next.length > maxPublicDomains ||
            new Set(next).size !== next.length ||
            !next.every(isPublicDomain)
          )
            return denied('VALIDATION_ERROR', 422);
          this.domains = next;
          if (!next.length) this.setPublic(false);
        }
        return ok({ domains: this.domains });
      }
    }
    if (route === '/admin/policy' && method === 'GET') return ok(policy);
    if (!['network', 'endpoints', 'harnesses'].includes(group)) return absent();
    if (method !== 'GET' && !validRevision(policy.revision)) return stale();
    if (group === 'network') {
      if (method === 'PATCH') {
        if (body.public_access_enabled && !this.domains.length) return conflict();
        this.setPublic(body.public_access_enabled === true);
      }
      return ok({ revision: policy.revision, public_access_enabled: this.isPublic });
    }
    if (group === 'endpoints') {
      if (method === 'POST') {
        const { harness_id, base_url } = body;
        if (
          (harness_id !== 'opencode' && harness_id !== 'dsh') ||
          typeof base_url !== 'string' ||
          !/^https:\/\/[\w.-]+(?:\/[\w./-]*)?$/.test(base_url) ||
          !isPublicDomain(new URL(base_url).hostname)
        )
          return denied('VALIDATION_ERROR', 422);
        this.endpoints.push({ id: id(), harness_id, base_url });
        policy.revision++;
      }
      if (method === 'DELETE') {
        if (!this.endpoints.some((e) => e.id === target)) return absent();
        this.endpoints = this.endpoints.filter((e) => e.id !== target);
        policy.revision++;
      }
      return ok(
        { items: this.endpoints, revision: policy.revision },
        method === 'POST' ? 201 : 200,
      );
    }
    if (group === 'harnesses') {
      const row = policy.harnesses.find((h) => h.harness_id === target);
      if (!row) return absent();
      if (row.enabled === body.enabled) return ok(policy);
      const personal = this.personal.get(owner.id)?.find((h) => h.harness_id === target);
      if (!personal) return denied('SERVICE_UNAVAILABLE', 503);
      row.enabled = personal.enabled = body.enabled === true;
      personal.revision++;
      this.record(row.enabled ? 'personal.enable' : 'personal.disable', owner.id);
      if (!row.enabled) this.connections.invalidate(row.harness_id);
      policy.revision++;
      return ok(policy);
    }
    return absent();
  }

  private setPublic(enabled: boolean) {
    if (!enabled)
      for (const [key, session] of this.sessions)
        if (session.device.entry === 'public') this.sessions.delete(key);
    this.isPublic = enabled;
    this.policy.revision++;
  }
}
