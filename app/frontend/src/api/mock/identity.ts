import { passwordError, passwordMinimum, registrationMinimum } from '@/lib/authForms';
import { mockAdminDemo } from './experience';
import { mockHarnessIds } from './accountHarness';
import type { IdentityFetch } from '../auth';
import { mockPage, MockConnections } from './personal';
import { sandboxMock } from './sandbox';
import type { ApiErrorCode, PersonalPage } from '@/types/api';
import type {
  AuditRecord,
  Authenticated,
  DeviceSession,
  Endpoint,
  Invitation,
  Permission,
  Policy,
  SessionContext,
  SessionView,
  UserRecord,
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
  owner: UserRecord;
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
  private speechInstalled = false;
  private native = { enabled: false, revision: 1 };
  readonly setupCode = id();
  private readonly setupExpires: number;
  private users: UserRecord[] = [];
  private acceptanceJobs = new Map<string, { id: string; items: { harness_id: string }[] }>();
  private connections = new MockConnections();
  private personal = new Map<string, PersonalPage[]>();
  private passwords = new Map<string, string>();
  private sessions = new Map<string, Session>();
  private invitations: Invitation[] = [];
  private codes = new Map<string, string>();
  private events: AuditRecord[] = [];
  private domains: string[] = [];
  private endpoints: Endpoint[] = [];
  private isPublic = false;
  private policy: Policy = {
    revision: 1,
    user_access_enabled: false,
    sandbox_mode: 'auto',
    ever_multi_user: false,
    harnesses: mockHarnessIds.map((harness_id) => ({
      harness_id,
      enabled: false,
    })),
  };

  constructor(
    private readonly now: () => number = Date.now,
    private readonly adminId = id(),
  ) {
    this.setupExpires = now() + 10 * minute;
  }

  private expire(time: number) {
    for (const [key, { details }] of this.sessions) {
      if (
        Math.min(Date.parse(details.idle_expires_at), Date.parse(details.absolute_expires_at)) <=
        time
      )
        this.sessions.delete(key);
    }
    for (const user of this.users) {
      if (user.recovery && Date.parse(user.recovery.expires_at) <= time) this.dropRecovery(user);
      if (
        user.state === 'pending_delete' &&
        user.delete_after &&
        Date.parse(user.delete_after) <= time
      )
        user.state = 'purging';
    }
    for (const invite of this.invitations) {
      if (invite.state === 'unused' && Date.parse(invite.expires_at) <= time) {
        invite.state = 'expired';
        this.codes.delete(invite.id);
      }
    }
  }

  private sessionView(
    entry: SessionContext['entry'],
    csrf: string,
    session?: Session,
  ): SessionView {
    const base = {
      entry,
      csrf_token: session?.csrf ?? csrf,
      user_access_enabled: this.policy.user_access_enabled,
      ...(entry === 'local' ? { setup_required: !this.users.length } : {}),
    };
    if (!session) return { ...base, state: 'anonymous' };
    if (Date.parse(session.details.access_expires_at) <= this.now())
      return { ...base, state: 'refresh_required', session: { id: session.details.id } };
    const { id, email, role } = session.owner;
    const permissions: Permission[] = ['workspace'];
    if (role === 'admin') {
      permissions.push('demo.manage', 'users.manage', 'policy.manage', 'harness.manage', 'audit.read');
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

  private dropRecovery(user: UserRecord) {
    if (user.recovery) this.codes.delete(user.recovery.id);
    user.recovery = null;
  }

  private revoke(user: UserRecord) {
    this.dropRecovery(user);
    for (const [key, session] of this.sessions)
      if (session.owner === user) this.sessions.delete(key);
  }

  private invalidate(invite: Invitation) {
    invite.revoked_at = stamp(this.now());
    invite.state = 'revoked';
    this.codes.delete(invite.id);
  }

  // Share the returned function between tabs for one cookie jar. Separate calls make devices.
  browser(entry: SessionContext['entry'] = 'local'): IdentityFetch {
    let sessionId: string = '';
    let csrf: string = id();
    return async (path, init) => {
      const url = new URL(path, 'https://fixture.invalid');
      const route = url.pathname.slice('/api/v1'.length);
      const method = init.method ?? 'GET';
      const headers = new Headers(init.headers);
      const write = method !== 'GET';
      const audio = route === '/speech/transcribe' && method === 'POST' &&
        headers.get('Content-Type') === 'application/octet-stream' && init.body instanceof ArrayBuffer;
      const payload = audio ? {} : JSON.parse(String(init.body ?? '{}'));
      const pwd = payload.password && (await fixtureTag(payload.password));
      const prior = payload.current_password && (await fixtureTag(payload.current_password));
      const time = this.now();
      const now = stamp(time);
      this.expire(time);
      const session = this.sessions.get(sessionId);
      const view = () => this.sessionView(entry, csrf, this.sessions.get(sessionId));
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
        const user = this.users.find((u) => u.email === payload.email);
        if (route === '/auth/login') {
          if (
            !user ||
            user.state !== 'active' ||
            (user.role === 'user' && !this.policy.user_access_enabled) ||
            this.passwords.get(user.id) !== pwd
          )
            return denied('LOGIN_FAILED', 401);
          const remember = payload.remember;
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
        if (!['/auth/setup', '/auth/register', '/auth/recover'].includes(route))
          return denied('SESSION_INVALID', 401);
        if (
          !pwd ||
          payload.password !== payload.password_confirm ||
          passwordError(
            payload.password,
            payload.email,
            route === '/auth/register' ? registrationMinimum : passwordMinimum,
          )
        )
          return denied('VALIDATION_ERROR', 422);
        if (route === '/auth/recover') {
          if (
            !this.policy.user_access_enabled ||
            user?.role !== 'user' ||
            user.state !== 'active' ||
            !user.recovery ||
            this.codes.get(user.recovery.id) !== payload.recovery_code
          )
            return denied('RECOVERY_FAILED', 422);
          this.passwords.set(user.id, pwd);
          this.revoke(user);
          user.revision++;
          this.record('recover', null, user.id);
          return done();
        }
        const setup = route === '/auth/setup';
        if (setup) {
          if (
            entry !== 'local' ||
            this.users.length ||
            time >= this.setupExpires ||
            payload.setup_code !== this.setupCode
          )
            return denied('SETUP_FAILED', 422);
        } else {
          const invite = this.invitations.find(
            (i) => i.state === 'unused' && this.codes.get(i.id) === payload.invite_code,
          );
          if (!this.policy.user_access_enabled) return denied('USER_ACCESS_CLOSED');
          if (user || !invite) return denied('REGISTRATION_FAILED', 422);
          invite.used_at = now;
          invite.state = 'used';
          this.codes.delete(invite.id);
        }
        const newUser: UserRecord = {
          id: setup ? this.adminId : id(),
          email: payload.email,
          role: setup ? 'admin' : 'user',
          state: 'active',
          revision: 1,
          created_at: now,
          delete_after: null,
          recovery: null,
        };
        this.users.unshift(newUser);
        this.personal.set(
          newUser.id,
          this.policy.harnesses.map(({ harness_id, enabled }) => mockPage(harness_id, enabled)),
        );
        this.passwords.set(newUser.id, pwd);
        this.record(setup ? 'setup' : 'register', null, newUser.id);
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
      if (route.startsWith('/speech/')) {
        if (audio) return this.speechInstalled ? ok({ text: '模拟语音输入。' }) : conflict();
        if (write && owner.role !== 'admin') return denied();
        if (method === 'POST' && route === '/speech/model/download') this.speechInstalled = true;
        else if (method === 'DELETE' && route === '/speech/model') this.speechInstalled = false;
        else if (!(method === 'GET' && route === '/speech/model') &&
                 !(method === 'POST' && route === '/speech/model/cancel')) return absent();
        const total = 241877259;
        return ok({ state: this.speechInstalled ? 'ready' : 'missing', total, received: this.speechInstalled ? total : 0 });
      }
      const recent = owner.role === 'admin' || Date.parse(details.reauth_until) > time;
      if (route === '/connection/endpoints' && method === 'GET')
        return ok({ items: this.endpoints });
      if (owner.role === 'admin' && /^\/connection\/[^/]+\/versions(\/check)?$/.test(route)) {
        const h = route.split('/')[2];
        if (!mockHarnessIds.includes(h)) return absent();
        const job = [...this.acceptanceJobs.values()]
          .reverse()
          .find((job) => job.items.some((i) => i.harness_id === h));
        return ok({
          current: {},
          recommended: {},
          previous: {},
          components: [],
          busy: false,
          installation: { stage: 'idle', task_id: null },
          install_reason: 'no_approved_package',
          readiness: 'not_selected',
          qualification: {
            repository_sync: false,
            paired: h === 'codex',
            components: h === 'codex' ? [
              { id: 'cli', label: 'Codex CLI', current_version: null, min_version: '0.178.0', max_version: '0.179.0' },
              { id: 'adapter', label: 'Codex ACP', current_version: null, min_version: '2.14.1', max_version: '2.17.0' },
            ] : [],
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
      if (route === '/connection/native' || route.endsWith('/native/refresh')) {
        if (owner.role !== 'admin') return denied();
        if (route === '/connection/native') {
          if (method === 'GET') return ok(this.native);
          if (method !== 'PATCH' || headers.get('If-Match') !== JSON.stringify(String(this.native.revision))) return conflict();
          this.native = { enabled: payload.enabled, revision: this.native.revision + 1 };
          return ok(this.native);
        }
        return this.native.enabled ? ok({ items: [], program_changed: false, unsupported: 0, components: [], approval: null }) : denied();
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
          recent,
          enabled:
            this.policy.harnesses.find((item) => item.harness_id === harness)?.enabled === true,
        });
        if (page.enabled !== before)
          this.record(page.enabled ? 'personal.enable' : 'personal.disable', owner.id);
        return result;
      }
      if (route === '/auth/reauth' && method === 'POST') {
        if (this.passwords.get(owner.id) !== pwd) return denied('LOGIN_FAILED', 401);
        details.reauth_until = stamp(time + 5 * minute);
        return ok(view());
      }
      if (route === '/auth/password' && method === 'POST') {
        if (owner.role !== 'admin') {
          if (payload.current_password == null) return denied('VALIDATION_ERROR', 422);
          if (this.passwords.get(owner.id) !== prior) return denied('LOGIN_FAILED', 401);
        }
        if (
          !pwd ||
          payload.password !== payload.password_confirm ||
          Array.from(payload.password).length < passwordMinimum ||
          Array.from(payload.password).length > 128
        )
          return denied('VALIDATION_ERROR', 422);
        this.passwords.set(owner.id, pwd);
        owner.revision++;
        this.revoke(owner);
        this.record('password', owner.id);
        return done();
      }
      if (!write && route === '/auth/sessions')
        return ok({
          items: [...this.sessions.values()]
            .filter((s) => s.owner === owner)
            .map((s) => ({ ...s.device, current: s === session })),
        });
      if (write && !recent) return denied('REAUTH_REQUIRED');
      if (method === 'DELETE' && route.startsWith('/auth/sessions/')) {
        const target = route.split('/')[3];
        if (this.sessions.get(target)?.owner !== owner) return absent();
        this.sessions.delete(target);
        return done();
      }
      if (route === '/auth/logout-all' && method === 'POST') {
        this.revoke(owner);
        owner.revision++;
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
          if (payload.harness_id !== 'codex' || !['cli','adapter'].includes(payload.component_id)) return denied('VALIDATION_ERROR', 422);
          return ok({local_version:null,latest_version:payload.component_id==='cli'?'0.179.0':'2.14.1',update_available:null,errors:[]});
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
      if (!write && route === '/security/sandbox') {
        const state = await sandboxMock()({ action: 'status' });
        return ok({
          ...state,
          mode: this.policy.sandbox_mode,
          revision: this.policy.revision,
          status: state.component.status,
        });
      }
      const response = this.admin(owner, entry, url, route, method, headers, payload);
      if (response.ok && write) this.record(method + ' ' + route.split('/')[2], owner.id);
      return response;
    };
  }

  private admin(
    owner: UserRecord,
    entry: SessionContext['entry'],
    url: URL,
    route: string,
    method: string,
    headers: Headers,
    body: Record<string, unknown>,
  ): Response {
    const validRevision = (revision: number) => headers.get('If-Match') === '"' + revision + '"';
    const stale = () => denied('REVISION_CONFLICT', 409);
    const [, , group, target, action, child] = route.split('/');
    const now = this.now();
    const policy = this.policy;
    if (group === 'demo') return mockAdminDemo(route, method, headers, body, policy);
    if (group === 'users') {
      if (!target && method === 'GET') return page(url, this.users);
      const user = this.users.find((u) => u.id === target);
      if (!user) return absent();
      if (user === owner || user.role !== 'user') return denied();
      if (!validRevision(user.revision)) return stale();
      if (action === 'recovery-codes') {
        if (!policy.user_access_enabled || user.state !== 'active') return conflict();
        if (method === 'DELETE') {
          if (user.recovery?.id !== child) return absent();
          this.dropRecovery(user);
          user.revision++;
          return done();
        }
        this.dropRecovery(user);
        const code = id();
        user.recovery = { id: id(), expires_at: stamp(now + 15 * minute) };
        this.codes.set(user.recovery.id, code);
        return ok({ ...user.recovery, code, revision: ++user.revision }, 201);
      }
      if (!action && method === 'DELETE' && ['active', 'disabled'].includes(user.state)) {
        user.state = 'pending_delete';
        user.delete_after = stamp(now + 7 * day);
        this.revoke(user);
      } else if (action === 'enable' && user.state === 'disabled') user.state = 'active';
      else if (action === 'disable' && user.state === 'active') {
        user.state = 'disabled';
        this.revoke(user);
      } else if (action === 'undo-delete' && user.state === 'pending_delete') {
        user.state = 'disabled';
        user.delete_after = null;
      } else return conflict();
      user.revision++;
      return ok(user, method === 'DELETE' ? 202 : 200);
    }
    if (group === 'invitations') {
      if (method === 'GET') return page(url, this.invitations);
      if (method === 'DELETE') {
        const invite = this.invitations.find((i) => i.id === target);
        if (!invite) return absent();
        if (invite.state !== 'unused') return conflict();
        this.invalidate(invite);
        return done();
      }
      if (!policy.user_access_enabled) return denied('USER_ACCESS_CLOSED');
      const invite: Invitation = {
        id: id(),
        created_at: stamp(now),
        expires_at: stamp(now + day),
        state: 'unused',
        used_at: null,
        revoked_at: null,
      };
      const code = id();
      this.codes.set(invite.id, code);
      this.invitations.unshift(invite);
      return ok({ ...invite, code }, 201);
    }
    if (group === 'audit') return page(url, this.events);
    if (group === 'network' || group === 'endpoints' || group === 'public-domains') {
      if (entry !== 'local') return denied();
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
      if (body.enabled === true) {
        const personal = this.personal.get(owner.id)?.find((h) => h.harness_id === target);
        if (!personal) return denied('SERVICE_UNAVAILABLE', 503);
        if (!personal.enabled) {
          personal.enabled = true;
          personal.revision++;
          this.record('personal.enable', owner.id);
        }
      }
      row.enabled = body.enabled === true;
      if (!row.enabled) this.connections.invalidate(row.harness_id);
      policy.revision++;
      return ok(policy);
    }
    if (group !== 'policy') return absent();
    if (method === 'PATCH') {
      if (Object.keys(body).length !== 1) return denied('VALIDATION_ERROR', 422);
      if (typeof body.user_access_enabled === 'boolean') {
        if (body.user_access_enabled && policy.sandbox_mode !== 'auto')
          return denied('SANDBOX_REQUIRED', 409);
        if (body.user_access_enabled) policy.ever_multi_user = true;
        else {
          for (const user of this.users) if (user.role === 'user') this.revoke(user);
          for (const invite of this.invitations)
            if (invite.state === 'unused') this.invalidate(invite);
        }
        policy.user_access_enabled = body.user_access_enabled;
      } else if (body.sandbox_mode === 'off' || body.sandbox_mode === 'auto') {
        if (policy.user_access_enabled && body.sandbox_mode === 'off')
          return denied('USER_ACCESS_OPEN', 409);
        if (policy.demo_enabled && body.sandbox_mode === 'off') return denied('DEMO_ACCESS_OPEN', 409);
        policy.sandbox_mode = body.sandbox_mode;
      } else return denied('VALIDATION_ERROR', 422);
      policy.revision++;
    }
    return ok(policy);
  }

  private setPublic(enabled: boolean) {
    if (!enabled)
      for (const [key, session] of this.sessions)
        if (session.device.entry === 'public') this.sessions.delete(key);
    this.isPublic = enabled;
    this.policy.revision++;
  }
}
