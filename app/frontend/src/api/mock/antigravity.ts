import type {
  AntigravityState,
  AntigravityCommand,
  AntigravityTest,
  AntigravityConnection,
} from '@/types/antigravity';
import type { CapabilitiesResponse, ModelCapability } from '@/types/api';
import { generateUuid } from '@/lib/utils';
import { failure } from './catalog';
import { idleInstallation } from './versions';

const id = () => generateUuid().replaceAll('-', '');
const candidate = {
  candidate_id: 'a'.repeat(64),
  source: 'path' as const,
  version: '1.6.0',
  path: '/mock/bin/agy',
};
const idle = () => ({ state: 'idle' as const, login_id: null, url: null });

// No credentials or authorization events enter the mock project snapshot.
export class MockAntigravity {
  private tools = new Map<string, { read: boolean; search: boolean }>();
  private pending?: { alias: string; replace_id?: string };
  private token = '';
  private state: AntigravityState = {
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
      recommended: { antigravity: candidate.version },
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
      installation: idleInstallation('antigravity'),
    },
  };
  preview() {
    this.token = id() + id();
    return { candidate: { token: this.token, account: 'd***o@example.test' } };
  }
  private add(
    method: AntigravityConnection['method'],
    data: { alias: string; replace_id?: string },
  ) {
    if (!this.state.program) failure('ANTIGRAVITY_MISSING');
    const list = this.state.connections;
    const index = list.findIndex((c) => c.id === data.replace_id);
    const enabled = list[index]?.enabled ?? true;
    if (index >= 0) list.splice(index, 1);
    list.push({
      id: id(),
      alias: data.alias,
      method,
      enabled,
      count: 2,
      verified: false,
      error: null,
    });
  }
  handle(cmd: AntigravityCommand, lan: boolean) {
    const s = this.state;
    s.lan_enabled = lan;
    switch (cmd.action) {
      case 'program':
        s.program =
          'path' in cmd.data
            ? cmd.data.path
              ? { ...candidate, source: 'manual', path: cmd.data.path }
              : null
            : candidate;
        s.candidates = s.program ? [] : [candidate];
        s.versions.current = s.program
          ? {
              antigravity: {
                source: s.program.source,
                version: s.program.version,
                managed: false,
                revoked: null,
              },
            }
          : {};
        break;
      case 'login/reuse':
        if (!this.token || cmd.data.token !== this.token) failure('ANTIGRAVITY_CHANGED');
        this.token = '';
        this.add('host', cmd.data);
        break;
      case 'login/start':
        this.pending = { ...cmd.data };
        s.login = { state: 'pending', login_id: id(), url: 'https://accounts.google.com/' };
        break;
      case 'login/complete':
        if (!this.pending || cmd.data.login_id !== s.login.login_id) failure('ANTIGRAVITY_CHANGED');
        this.add('private', this.pending);
        s.login = idle();
        this.pending = undefined;
        break;
      case 'cancel':
        s.login = idle();
        this.token = '';
        this.pending = undefined;
        break;
      case 'connections':
        if (!cmd.data.key || cmd.data.alias.includes(cmd.data.key)) failure('VALIDATION_ERROR');
        this.add('gemini_key', cmd.data);
        break;
      case 'edit':
        Object.assign(s.connections.find((c) => c.id === cmd.id) ?? {}, cmd.data);
        break;
      case 'disconnect':
        s.connections = s.connections.filter((c) => c.id !== cmd.id);
        break;
      case 'download-source':
        s.versions.download_source = cmd.data.download_source;
    }
    return structuredClone(s);
  }
  verify(data: AntigravityTest) {
    const c = this.state.connections.find((c) => c.enabled && c.id === data.model.split(':')[1]);
    if (!c || !data.confirmed) failure('ANTIGRAVITY_CHANGED');
    c.verified = true;
    const result = { read: data.read, search: data.search };
    this.tools.set(data.model, result);
    return result;
  }
  caps(primary: CapabilitiesResponse): CapabilitiesResponse {
    const models: ModelCapability[] = [];
    for (const c of this.state.connections.filter((c) => c.enabled)) {
      const google = c.method !== 'gemini_key';
      const source = google ? 'google' : 'gemini_key';
      for (const i of [0, 1]) {
        const id = 'agy:' + c.id + ':' + String(i).repeat(32);
        const tools = this.tools.get(id);
        models.push({
          id,
          available: !!this.state.program,
          source,
          billing: google ? 'account' : 'paid',
          connection_id: c.id,
          connection_label: c.alias,
          native_id: 'demo-' + i,
          label:
            '示例模型 ' +
            (i + 1) +
            '（' +
            c.alias +
            ' · ' +
            (google ? 'Google' : 'Gemini API Key') +
            '）',
          supports_effort: !i,
          efforts: i
            ? []
            : [
                { value: 'low', label: '低' },
                { value: 'high', label: '高' },
              ],
          search_available: !!tools?.search,
          files: {
            vision: false,
            native_image_extensions: [],
            readable_extensions: tools?.read ? (primary.files?.extensions ?? []) : [],
          },
          pool_id: 'antigravity:' + c.id + ':gemini',
          supported_usage_fields: { context: true, five_hour: google, week: google },
        });
      }
    }
    const ready = models.some((m) => m.available);
    return {
      harness_id: 'antigravity',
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
