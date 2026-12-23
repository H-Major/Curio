// Synthetic, browser-local grants. Only the Mock bundle imports this module.
import type { IdentityFetch } from '../auth';
import type { Authenticated, DemoPolicy, Policy } from '@/types/auth';
import { createDefaultCapabilities } from './seedData';
import { MockCurioServer } from './mockServer';

const storageKey = 'curio.mock.demo.v1';
const seed = createDefaultCapabilities();
type State = { key: string; epoch: number; enabled: boolean; group: boolean; models: string[] };
const blank = (): State => ({ key: '', epoch: 0, enabled: false, group: false, models: [] });
function read(): State {
  try {
    return JSON.parse(localStorage.getItem(storageKey) ?? 'null') ?? blank();
  } catch {
    return blank();
  }
}
const reply = (value: unknown) => Response.json(value);
const reject = (code = 'DEMO_UNAVAILABLE', status = 403) => Response.json({ code }, { status });
export function mockAdminDemo(
  route: string,
  method: string,
  headers: Headers,
  body: Record<string, unknown>,
  policy: Policy,
) {
  const demo = read();
  const snapshot = (): DemoPolicy => ({
    revision: policy.revision,
    can_copy: demo.enabled,
    link_issued: !!demo.key,
    state: demo.enabled ? 'ready' : 'off',
    enabled: demo.enabled,
    sandbox_mode: policy.sandbox_mode,
    harnesses: [
      {
        harness_id: seed.harness_id,
        display_name: 'Codex',
        enabled: demo.group,
        selected_count: demo.models.length,
        available_count: demo.group ? demo.models.length : 0,
        catalog_state: 'ready',
      },
    ],
  });
  if (route === '/admin/demo' && method === 'GET') return reply(snapshot());
  if (route === '/admin/demo/link' && demo.enabled)
    return reply({ url: location.origin + '/#demo=' + demo.key, revision: policy.revision });
  if (route.endsWith('/models/query'))
    return reply({
      revision: policy.revision,
      catalog: { revision: String(policy.revision), complete: true, next_cursor: null },
      items: seed.models
        .filter(
          (m) =>
            m.available &&
            (!body.selected_only || demo.models.includes(m.id)) &&
            (m.label ?? m.id).toLowerCase().includes(String(body.q ?? '').toLowerCase()),
        )
        .map((m) => ({
          model_label: m.label ?? m.id,
          connection_label: '模拟连接',
          option_id: m.id,
          source_tags: [],
          provider: 'codex',
          selected: demo.models.includes(m.id),
          available: true,
          reason: null,
        })),
    });
  if (headers.get('If-Match') !== JSON.stringify(String(policy.revision)))
    return reject('REVISION_CONFLICT', 409);
  if (route === '/admin/demo' && method === 'PATCH') {
    if (body.enabled && policy.sandbox_mode !== 'auto') return reject('SANDBOX_REQUIRED', 409);
    demo.enabled = !!body.enabled;
    if (!demo.enabled) demo.epoch++;
    else {
      demo.key ||= 'mock-' + crypto.randomUUID();
      policy.ever_multi_user = true;
    }
    policy.demo_enabled = demo.enabled;
  } else if (route === '/admin/demo/rotate') {
    demo.key = 'mock-' + crypto.randomUUID();
    demo.epoch++;
  } else if (route.endsWith('/models')) {
    const id = String(body.option_id);
    demo.models = demo.models.filter((m) => m !== id);
    if (body.selected) demo.models.push(id);
  } else if (route.endsWith('/codex')) demo.group = !!body.enabled;
  else return reject();
  localStorage.setItem(storageKey, JSON.stringify(demo));
  policy.revision++;
  return reply(snapshot());
}

export function mockVisitor() {
  const shared = read();
  const transport = new MockCurioServer({ persist: false });
  const apply = (state: State) => {
    const caps = createDefaultCapabilities();
    caps.auth_account = null;
    caps.models = caps.models.filter((m) => state.group && state.models.includes(m.id));
    if (!caps.models.some((m) => m.id === caps.default_model))
      caps.default_model = caps.models[0]?.id ?? null;
    transport.state.capabilities = caps;
  };
  apply(shared);
  let logged = false;
  const id = crypto.randomUUID();
  const later = (ms: number) => new Date(Date.now() + ms).toISOString();
  const base = { entry: 'public' as const, csrf_token: id, user_access_enabled: false };
  const session: Authenticated = {
    ...base,
    state: 'authenticated',
    permissions: ['workspace', 'demo.preview'],
    user: { role: 'demo', email: '', id: '719de104-2b3e-4d4c-89b2-47ceec96f039' },
    session: {
      id,
      remember: false,
      access_expires_at: later(900000),
      idle_expires_at: later(1800000),
      absolute_expires_at: later(43200000),
      reauth_until: later(0),
    },
  };
  const fetch: IdentityFetch = async (path, init) => {
    const state = read();
    const active = state.enabled && state.key.startsWith('mock-') && state.epoch === shared.epoch;
    if (path.endsWith('/auth/session'))
      return reply(logged && active ? session : { ...base, state: 'anonymous' });
    const data = JSON.parse(String(init.body ?? '{}'));
    if (!active) return reject();
    if (path.endsWith('/prepare') && data.key === state.key)
      return reply({ intent_id: 'mock-' + state.epoch, expires_at: later(1800000) });
    if (path.endsWith('/enter') && data.intent_id === 'mock-' + state.epoch) {
      logged = true;
      return reply(session);
    }
    if (logged && path.endsWith('/logout')) {
      logged = false;
      return new Response(null, { status: 204 });
    }
    if (logged && path.endsWith('/refresh')) {
      session.session.access_expires_at = later(900000);
      return reply(session);
    }
    return reject();
  };
  return { fetch, transport };
}
