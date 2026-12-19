import type {
  DshConnection,
  DshCommand,
  DshState,
  DshVerify,
  DshImport,
  DshRoute,
} from '@/types/dsh';
import type { CapabilitiesResponse, ModelCapability } from '@/types/api';
import { generateUuid } from '@/lib/utils';
import { failure } from './catalog';
import { idleInstallation } from './versions';

const id = () => generateUuid().replaceAll('-', '');
const candidate = {
  candidate_id: 'a'.repeat(64),
  source: 'cli' as const,
  version: '0.3.0-rc.3',
  path: '/mock/bin/dsh',
};
const idle = () => ({ state: 'idle' as const, login_id: null, url: null, masked_identity: null });

// No credentials or authorization events enter the mock project snapshot.
export class MockDsh {
  private tools = new Map<string, { read: boolean; search: boolean }>();
  private pending?: { alias: string; replace_id?: string };
  private previewItem?: DshImport;
  private state: DshState = {
    platform: 'linux',
    reader_ready: true,
    private_login: true,
    program: null,
    candidates: [candidate],
    error: null,
    lan_enabled: true,
    lan_paused: false,
    paused_models: null,
    connections: [],
    login: idle(),
    versions: {
      current: {},
      recommended: { dsh: candidate.version },
      previous: {},
      fallback_count: 0,
      download_size: 0,
      download_source: 'auto',
      mirror: false,
      last_success: null,
      check_error: null,
      unavailable: null,
      update: null,
      update_error: null,
      rollback: null,
      rollback_error: null,
      installation: idleInstallation('dsh'),
    },
  };
  preview() {
    const item: DshImport = {
      kind: 'custom',
      profile: '本机示例',
      masked_identity: null,
      base_url: 'http://127.0.0.1:8000/v1',
      protocol: 'openai_chat',
      models: [{ id: 'example' }],
      candidate_id: id(),
      existing_id: this.state.connections.find((c) => c.origin === 'host')?.id ?? null,
      unavailable_reason: null,
      expires_at: Date.now() / 1000 + 300,
    };
    this.previewItem = item;
    return { items: [structuredClone(item)] };
  }
  private add(
    data: { alias: string; replace_id?: string },
    route: DshRoute,
    origin: DshConnection['origin'] = 'app',
  ) {
    if (!this.state.program) failure('DSH_MISSING');
    const list = this.state.connections;
    const old = list.find((c) => c.id === data.replace_id);
    const models = route.models.map((m) => ({ ...m }));
    const c: DshConnection = {
      id: id(),
      kind: route.kind,
      alias: data.alias,
      origin,
      enabled: old?.enabled ?? true,
      auth_status: 'unknown',
      verified: false,
      count: models.length || 2,
      balance: null,
      error: null,
      protocol: route.protocol,
      base_url: route.base_url,
      models,
      masked_identity: route.masked_identity,
    };
    if (old) list.splice(list.indexOf(old), 1);
    list.push(c);
  }
  handle(cmd: DshCommand, lan: boolean) {
    const s = this.state;
    s.lan_enabled = lan;
    switch (cmd.action) {
      case 'program':
        s.program =
          'path' in cmd.data
            ? cmd.data.path
              ? { ...candidate, path: cmd.data.path }
              : null
            : candidate;
        s.candidates = s.program ? [] : [candidate];
        s.versions.current = s.program
          ? {
              dsh: {
                source: s.program.source,
                version: s.program.version,
                managed: false,
                revoked: null,
              },
            }
          : {};
        break;
      case 'imports/confirm':
        if (!this.previewItem || cmd.data.candidate_id !== this.previewItem.candidate_id)
          failure('DSH_IMPORT_CHANGED');
        this.add(cmd.data, this.previewItem, 'host');
        this.previewItem = undefined;
        break;
      case 'login/start':
        this.pending = cmd.data;
        s.login = {
          state: 'ready',
          login_id: id(),
          masked_identity: 'd***o@example.test',
          url: null,
        };
        break;
      case 'login/complete':
        if (!this.pending || cmd.data.login_id !== s.login.login_id) failure('DSH_RECONFIRM');
        this.add(this.pending, {
          kind: 'account',
          masked_identity: s.login.masked_identity,
          models: [],
        });
        this.pending = undefined;
        s.login = idle();
        break;
      case 'cancel':
        this.pending = undefined;
        s.login = idle();
        break;
      case 'connections':
        if (cmd.data.key && cmd.data.alias.includes(cmd.data.key)) failure('VALIDATION_ERROR');
        this.add(cmd.data, cmd.data.kind === 'custom' ? cmd.data : { kind: 'api_key', models: [] });
        break;
      case 'edit': {
        const c = s.connections.find((c) => c.id === cmd.id);
        if (c) {
          Object.assign(c, cmd.data);
          if (cmd.data.models) c.count = cmd.data.models.length;
        }
        break;
      }
      case 'disconnect':
        s.connections = s.connections.filter((c) => c.id !== cmd.id);
        break;
      case 'download-source':
        s.versions.download_source = cmd.data.download_source;
    }
    return structuredClone(s);
  }
  verify(data: DshVerify) {
    const c = this.state.connections.find((c) => c.enabled && data.model.startsWith('dsh-' + c.id));
    if (!c || !data.confirmed) failure('DSH_RECONFIRM');
    const read = data.read,
      search = data.search && c.kind !== 'custom';
    c.verified = true;
    this.tools.set(data.model, { read, search });
    return { text: true, read, search, read_search: read && search };
  }
  caps(primary: CapabilitiesResponse): CapabilitiesResponse {
    const models: ModelCapability[] = [];
    for (const c of this.state.connections.filter((c) => c.enabled)) {
      const entries = c.models.length ? c.models : [{ id: 'demo-1' }, { id: 'demo-2' }];
      entries.forEach((m, i) => {
        const id = 'dsh-' + c.id + String(i).padStart(8, '0');
        const tools = this.tools.get(id);
        models.push({
          id,
          available: !!this.state.program,
          source: c.kind,
          billing: c.kind === 'api_key' ? 'paid' : 'unknown',
          connection_id: c.id,
          connection_label: c.alias,
          native_id: m.id,
          label: (m.label || m.id) + ' · ' + c.alias,
          supports_effort: false,
          efforts: [],
          search_available: !!tools?.search,
          read_search_available: !!(tools?.search && tools.read),
          pool_id: 'dsh:' + c.id,
          files: {
            vision: false,
            native_image_extensions: [],
            readable_extensions: tools?.read ? (primary.files?.extensions ?? []) : [],
          },
          supported_usage_fields: { context: true, five_hour: false, week: false },
        });
      });
    }
    const ready = models.some((m) => m.available);
    return {
      harness_id: 'dsh',
      auth_account: null,
      auth_status: ready ? 'authenticated' : 'unknown',
      connection_status: ready ? 'connected' : 'disconnected',
      connection_message: null,
      checked_at: new Date().toISOString(),
      default_model: null,
      default_effort: null,
      models,
      files: primary.files,
      search_available: models.some((m) => m.search_available),
      supported_usage_fields: { context: true, five_hour: false, week: false },
    };
  }
}
