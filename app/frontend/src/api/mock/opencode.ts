import { idleInstallation } from './versions';
import { generateUuid } from '@/lib/utils';
import { effortPattern, effortPresets, openCodeUses, sourceNames } from '@/lib/opencode';
import type {
  CapabilitiesResponse,
  GlobalSettings,
  ModelCapability,
  QuotaUsage,
} from '@/types/api';
import type {
  LocalOpenCodeProvider,
  OpenCodeCommand,
  OpenCodeConnection,
  OpenCodeSource,
  OpenCodeState,
} from '@/types/opencode';
import type { MockDbState } from './seedData';
import { failure } from './catalog';

function initial(): OpenCodeState {
  return {
    local: true,
    platform: 'linux',
    program_source: 'app',
    program_path: '/mock/opencode-home/bin/opencode',
    desktop_candidate: null,
    enabled: false,
    path: '',
    version: '2.5.1',
    install_version: '2.5.1',
    installing: false,
    downloaded: 0,
    download_size: 0,
    download_source: 'auto',
    installation: idleInstallation('opencode'),
    error: null,
    login: { state: 'idle', url: null },
    connections: [],
    providers: {
      openai: 'OpenAI',
      anthropic: 'Anthropic',
      google: 'Google Gemini',
      deepseek: 'DeepSeek',
      'alibaba-cn': '通义千问',
      zhipuai: '智谱',
      'moonshotai-cn': '月之暗面',
      alibaba: '通义千问（国际）',
      moonshotai: 'Moonshot AI（国际）',
      zai: 'Z.AI（国际）',
    },
  };
}

function models(
  c: OpenCodeConnection,
  enabled: boolean,
  overrides: Record<string, string[]> = {},
): ModelCapability[] {
  const entries: [OpenCodeSource, string, string][] =
    c.kind === 'console'
      ? [
          ['go', 'opencode-go/kimi-k3', 'Kimi K3'],
          ['zen', 'opencode/kimi-k3', 'Kimi K3'],
          ['free', 'opencode/trial', '试用模型'],
        ]
      : c.kind === 'free'
        ? [
            ['free', 'opencode/trial', '试用模型'],
            ['free', 'opencode/trial-2', '轻量模型'],
          ]
        : [[c.kind, c.provider + '/' + (c.model_id ?? 'chat'), c.model_id ?? 'Chat']];
  return entries.map(([source, native_id, label]) => {
    const billing =
      source === 'free' ? 'free' : source === 'go' || source === 'zen' ? 'paid' : 'provider';
    const name = c.kind === 'provider' || c.kind === 'custom' ? c.alias : sourceNames[source];
    const id = ['oc', c.id, source, billing, native_id].join(':');
    const native = source === 'go' || source === 'zen';
    const base = native ? ['default', 'high'] : effortPresets;
    const efforts = (overrides[id] ?? base).map((value) => ({
      value,
      label: value === 'default' ? '模型默认' : native && value === 'high' ? '高' : value,
    }));
    return {
      id,
      label: label + '（' + name + '）',
      source,
      native_id,
      billing,
      supported_usage_fields: {
        context: true,
        five_hour: source === 'go',
        week: source === 'go',
        monthly: source === 'go',
      },
      connection_id: c.id,
      connection_label: c.alias,
      lan_enabled: c.lan_enabled,
      available: enabled,
      search_available: true,
      supports_effort: true,
      effort_source: overrides[id] ? 'manual' : native ? 'native' : 'fallback',
      original_efforts: overrides[id] ? base : null,
      efforts,
      pool_id: 'opencode:' + c.id + ':' + source,
    };
  });
}

export function openCodeCaps(db: MockDbState): CapabilitiesResponse {
  const state = db.opencode ?? initial();
  const ready = state.enabled && state.connections.some((c) => c.enabled !== false);
  const files = ready ? db.capabilities.files : undefined;
  return {
    harness_id: 'opencode',
    search_available: ready,
    files,
    connection_status: state.enabled ? 'connected' : 'disconnected',
    connection_message: state.enabled ? null : '请在 Harness 设置中连接 OpenCode',
    checked_at: new Date().toISOString(),
    auth_status: 'unknown',
    auth_account: null,
    default_model: null,
    default_effort: null,
    models: state.connections
      .filter((c) => c.enabled !== false)
      .flatMap((c) => models(c, state.enabled, db.openCodeEfforts))
      .map((model) => ({
        ...model,
        files: {
          vision: false,
          native_image_extensions: [],
          readable_extensions: files?.extensions ?? [],
        },
      })),
    supported_usage_fields: { context: true, five_hour: false, week: false, monthly: false },
  };
}

export function mockCapabilities(db: MockDbState, agy?: CapabilitiesResponse, dsh?: CapabilitiesResponse): CapabilitiesResponse {
  const primary = db.capabilities;
  return structuredClone({ ...primary, harnesses: [primary, openCodeCaps(db), ...(agy ? [agy] : []), ...(dsh ? [dsh] : [])] });
}

export function mockLocalProviders(db: MockDbState): LocalOpenCodeProvider[] {
  const state = db.opencode ?? initial();
  if (!state.local) failure('PERMISSION_DENIED');
  const items: LocalOpenCodeProvider[] = [
    {
      id: 'mock-console',
      provider: 'opencode',
      kind: 'console',
      name: 'OpenCode',
      method: 'oauth',
      models: 0,
      destination: null,
      account: 0,
      active: true,
      status: 'available',
    },
    {
      id: 'mock-deepseek',
      provider: 'deepseek',
      kind: 'provider',
      name: 'DeepSeek',
      method: 'key',
      models: 0,
      destination: null,
      account: 0,
      active: true,
      status: 'available',
    },
    {
      id: 'mock-custom',
      provider: 'local-service',
      kind: 'custom',
      name: 'local-service',
      method: 'anonymous',
      models: 1,
      destination: 'localhost:11434',
      account: 0,
      active: false,
      status: 'available',
    },
  ];
  for (const item of items) {
    if (
      state.connections.some(
        (c) =>
          c.kind === item.kind &&
          (item.kind === 'custom'
            ? c.base_url === 'http://localhost:11434/v1'
            : c.provider === item.provider),
      )
    )
      item.status = 'configured';
  }
  return items;
}

export function mockOpenCode(db: MockDbState, cmd: OpenCodeCommand): OpenCodeState {
  const state = (db.opencode ??= initial());
  for (const c of state.connections) c.enabled ??= true;
  if (cmd.action === 'import') {
    const source = mockLocalProviders(db).find((c) => c.id === cmd.id);
    if (!source || source.status !== 'available') failure('OPENCODE_LOCAL_CHANGED');
    if (source.kind === 'console')
      return mockOpenCode(db, { action: 'login', data: { kind: 'console' } });
    return mockOpenCode(db, {
      action: 'connect',
      data:
        source.kind === 'custom'
          ? {
              kind: 'custom',
              base_url: 'http://localhost:11434/v1',
              alias: source.name,
              model_id: 'chat',
            }
          : { kind: 'provider', provider: source.provider, key: 'mock' },
    });
  }
  if (cmd.action === 'program') {
    if (!state.local) failure('PERMISSION_DENIED');
    const { path, candidate_id, enabled } = cmd.data;
    if (candidate_id) {
      if (path !== undefined) failure('VALIDATION_ERROR');
      const candidate = state.desktop_candidate;
      if (!candidate || candidate.candidate_id !== candidate_id) failure('PROGRAM_CHANGED');
      state.path = state.program_path = candidate.path;
      state.version = candidate.version;
      state.program_source = 'desktop';
      state.desktop_candidate = null;
      state.error = null;
    } else if (path !== undefined) {
      state.path = path;
      state.program_path = path || '/mock/bin/opencode';
      const desktop = /(?:\.app|opencode-cli(?:\.exe)?|[/\\]OpenCode)$/.test(path);
      state.program_source = !path ? 'path' : desktop ? 'desktop' : 'manual';
      state.version ??= '2.5.1';
      state.desktop_candidate = null;
      state.error = null;
    }
    if (enabled !== undefined) state.enabled = enabled;
  }
  if (cmd.action === 'download-source') state.download_source = cmd.data.download_source;
  if (cmd.action === 'install') {
    state.error = null;
    state.path = '';
    state.program_source = 'app';
    state.program_path = '/mock/opencode-home/bin/opencode';
    state.desktop_candidate = null;
    state.version = state.install_version;
    state.installation = { ...idleInstallation('opencode'), task_id: 'mock-oc', stage: 'completed' };
  }
  if (cmd.action === 'install/cancel' && state.installation?.task_id === cmd.data.task_id && state.installation.cancellable) {
    state.installing = false;
    state.installation.stage = 'cancelled';
  }
  if (cmd.action === 'efforts') {
    if (!state.local) failure('PERMISSION_DENIED');
    const { id, model, efforts } = cmd;
    const m = openCodeCaps(db).models.find((m) => m.connection_id === id && m.id === model);
    if (!m?.available) failure('OPENCODE_CHANGED');
    if (
      efforts &&
      (efforts[0] !== 'default' ||
        efforts.length > 32 ||
        new Set(efforts).size !== efforts.length ||
        efforts.some((name) => !effortPattern.test(name)))
    )
      failure('UNSUPPORTED_EFFORT');
    const allowed = efforts ?? m.original_efforts ?? m.efforts.map((e) => e.value);
    if (
      openCodeUses(db.settings).some(
        (u) => u.id === model && u.effort && !allowed.includes(u.effort),
      )
    )
      failure('OPENCODE_EFFORT_IN_USE');
    if (efforts) (db.openCodeEfforts ??= {})[model] = efforts;
    else delete db.openCodeEfforts?.[model];
  }
  if (cmd.action === 'check') {
    for (const c of state.connections) if (c.enabled) c.checked_at = new Date().toISOString();
  }
  if (cmd.action === 'cancel') state.login = { state: 'idle', url: null };
  if (cmd.action === 'disconnect' || cmd.action === 'share' || cmd.action === 'activate') {
    const c = state.connections.find((c) => c.id === cmd.id);
    if (!c) failure('NOT_FOUND');
    if (cmd.action === 'share') c.lan_enabled = cmd.enabled;
    else if (cmd.action === 'activate') {
      if (cmd.enabled && !state.enabled) failure('OPENCODE_UNAVAILABLE');
      c.enabled = cmd.enabled;
      if (cmd.enabled) c.checked_at = new Date().toISOString();
    } else state.connections = state.connections.filter((item) => item !== c);
  }
  if (cmd.action === 'connect' || cmd.action === 'login') {
    const { kind, replace_id, alias } = cmd.data;
    const data = cmd.action === 'connect' ? cmd.data : undefined;
    const provider = data?.provider ?? (kind === 'custom' ? 'ct-custom' : 'opencode');
    const id = generateUuid();
    const connections = state.connections.filter((c) => c.id !== replace_id);
    if (
      connections.some(
        (c) =>
          c.kind === kind &&
          c.provider === provider &&
          (kind !== 'custom' || c.base_url === data?.base_url),
      )
    )
      failure('OPENCODE_CHANGED');
    if (cmd.action === 'login') state.login = { state: 'complete', url: null };
    const now = Date.now();
    const quota: QuotaUsage | null =
      kind === 'console'
        ? {
            pool_id: 'opencode:' + id + ':go',
            seq: 1,
            five_hour_percent: 42,
            week_percent: 67,
            monthly_percent: 18,
            supported_usage_fields: { context: true, five_hour: true, week: true, monthly: true },
            resets_at: { five_hour: now + 3600000, week: now + 86400000, monthly: now + 604800000 },
          }
        : null;
    // 仅保存模拟状态，任何连接凭据都不进入 Mock 的持久数据。
    connections.push({
      id,
      provider,
      kind,
      alias:
        alias ||
        state.providers[provider] ||
        (kind === 'free' ? 'OpenCode Free' : kind === 'custom' ? '兼容服务' : '模拟工作区'),
      base_url: data?.base_url ?? null,
      model_id: data?.model_id ?? null,
      enabled: state.connections.find((c) => c.id === replace_id)?.enabled ?? true,
      lan_enabled: false,
      method: cmd.action === 'login' ? 'oauth' : data?.key ? 'key' : 'anonymous',
      error: null,
      checked_at: new Date().toISOString(),
      last_success: {},
      last_call_error: null,
      go: quota ? 'present' : 'unknown',
      budgets: [],
      nodes: 0,
      quota,
    });
    state.connections = connections;
    state.enabled = true;
  }
  for (const c of state.connections) {
    c.nodes = Object.values(db.branches).filter((b) =>
      b.next_model?.startsWith('oc:' + c.id + ':'),
    ).length;
  }
  const snapshot = structuredClone(state);
  for (const c of snapshot.connections) {
    if (!c.enabled) {
      c.quota = null;
      c.budgets = [];
      c.go = 'unknown';
    }
  }
  return snapshot;
}

export function validateMockPreferences(
  db: MockDbState,
  next: GlobalSettings,
  patch: Partial<GlobalSettings>,
  agy?: CapabilitiesResponse,
  dsh?: CapabilitiesResponse,
) {
  for (const selected of [next.harness_preferences?.antigravity, next.harness_preferences?.dsh]) {
  if (selected && [selected.model, next.title_config?.model, next.branch_summary?.model].some(m=>m && selected.hidden_models.includes(m))) failure('MODEL_VISIBILITY_CONFLICT');
  }
  const title = next.title_config;
  const prefs = next.harness_preferences?.opencode;
  const caps = openCodeCaps(db);
  if (prefs?.model) {
    const m = caps.models.find((m) => m.id === prefs.model);
    if (prefs.model !== db.settings.harness_preferences?.opencode?.model) {
      if (!m?.available || !m.connection_id) failure('OPENCODE_CHANGED');
      const ids = ((prefs.visible_models ??= {})[m.connection_id] ??= []);
      if (!ids.includes(m.id)) ids.push(m.id);
    }
    if (m?.connection_id && !prefs.visible_models?.[m.connection_id]?.includes(m.id))
      failure('MODEL_VISIBILITY_CONFLICT');
  }
  if (title?.harness_id === 'opencode') {
    if (
      !title.connection_id ||
      !prefs?.visible_models?.[title.connection_id]?.includes(title.model)
    )
      failure('MODEL_VISIBILITY_CONFLICT');
    const m = caps.models.find((m) => m.id === title.model);
    if (
      patch.title_config &&
      (!m || m.connection_id !== title.connection_id || m.source !== title.source)
    )
      failure('OPENCODE_CHANGED');
  }
  const summary = next.branch_summary;
  if (summary?.harness_id === 'opencode') {
    const visible = (s: GlobalSettings) =>
      Object.values(s.harness_preferences?.opencode?.visible_models ?? {}).some((ids) =>
        ids.includes(summary.model),
      );
    if ((patch.branch_summary || visible(db.settings)) && !visible(next))
      failure('MODEL_VISIBILITY_CONFLICT');
  }
  if (patch.branch_summary) {
    const { harness_id, model, effort } = patch.branch_summary;
    const service = harness_id === 'dsh' && dsh ? dsh : harness_id === 'antigravity' && agy ? agy : harness_id === 'opencode' ? caps : db.capabilities;
    const cap = service.models.find((m) => m.id === model && m.available);
    if (!cap || service.harness_id !== harness_id) failure('SUMMARY_UNAVAILABLE');
    if (effort != null && !cap.efforts.some((option) => option.value === effort))
      failure('UNSUPPORTED_EFFORT');
  }
}
