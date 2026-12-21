import type { DshCommand, DshVerify } from '@/types/dsh';
import type { Program, VersionCommand } from '@/types/versions';
import { computed, ref, shallowRef, watch } from 'vue';
import { defineStore } from 'pinia';
import { rememberCanvas } from '@/lib/canvas';
import type { AntigravityCommand, AntigravityTest } from '@/types/antigravity';
import type { CodexCommand } from '@/types/codex';
import type { OpenCodeCommand } from '@/types/opencode';
import type { SandboxCommand } from '@/types/sandbox';
import { ApiError } from '@/api/errors';
import { uiKey, useDevicePreferences } from '@/lib/devicePreferences';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { useUsageStore } from './usage';
import type { PublicDomainUpdate } from '@/api/http';
import { getApiClient } from '@/api/transport';
import {
  ACCENT_PRESETS,
  ACCENT_CSS_VARS,
  applyAccentToDom,
  DEFAULT_ACCENT_COLOR,
  DEFAULT_CUSTOM_ACCENT_HEX,
  isAccentColorPreference,
  normalizeHexColor,
  type AccentColorPreference,
} from '@/lib/accentTheme';
import {
  DEFAULT_MARKDOWN_THEME,
  getMarkdownThemeOption,
  isMarkdownThemeId,
  type MarkdownThemeId,
} from '@/lib/markdownTheme';
import { pushToast } from '@/lib/toast';
import { clamp } from '@/lib/utils';
import type {
  AccountCapabilities,
  AccountHarness,
  AccountSettings,
  PersonalPatch,
  PersonalSettings,
  BackupRecord,
  CapabilitiesResponse,
  GlobalSettings,
  ModelCapability,
  PatchGlobalSettingsRequest,
  ResponseVerbosity,
} from '@/types/api';

function legacyClient() {
  const device = useDevicePreferences();
  if (!device.legacy || !device.live()) throw new Error('旧版设置暂不可用');
  return getApiClient();
}

// 本机候选项只在导入弹窗打开时读取，不进入 Pinia 或浏览器存储。
export function listLocalOpenCodeProviders() {
  return legacyClient().localOpenCodeProviders();
}

// 认证命令含一次性凭据，在状态层直接发送，避免 Pinia action 记录参数。
export function manageOpenCode(command: OpenCodeCommand) {
  return legacyClient().opencode(command);
}

export function manageDsh(command: DshCommand) {
  return legacyClient().dsh(command);
}
export function previewDsh() {
  return legacyClient().dshImports();
}
export function verifyDsh(data: DshVerify) {
  return legacyClient().verifyDsh(data);
}

export function manageAntigravity(command: AntigravityCommand) {
  return legacyClient().antigravity(command);
}
export function previewGoogle() {
  return legacyClient().previewGoogle();
}
export function verifyAntigravity(data: AntigravityTest) {
  return legacyClient().verifyAntigravity(data);
}

// Keep local paths and candidate IDs out of global settings, state snapshots and backups.
export function manageCodex(command: CodexCommand) {
  return legacyClient().codex(command);
}

// Version actions are bound to this machine and never persisted in Pinia.
export function manageVersions(harness: Program, command: VersionCommand) {
  return legacyClient().versions(harness, command);
}

export function managePublicDomains(update?: PublicDomainUpdate) {
  return legacyClient().publicDomains(update);
}

export function manageSandbox(command: SandboxCommand) {
  return legacyClient().sandbox(command);
}

export type ThemeMode = 'light' | 'dark' | 'system';
export type SendShortcut = 'enter' | 'ctrl_enter';
export type WorkspaceViewMode = 'single' | 'dual';
export { ACCENT_PRESETS, type AccentColorPreference, type AccentPresetId } from '@/lib/accentTheme';
export { MARKDOWN_THEMES, type MarkdownThemeId, type MarkdownThemeOption } from '@/lib/markdownTheme';
export type { ResponseVerbosity } from '@/types/api';

export const RESPONSE_VERBOSITY_OPTIONS: ReadonlyArray<{
  value: ResponseVerbosity;
  label: string;
  description: string;
}> = [
  { value: 'concise', label: '简洁', description: '直奔重点和结论，少铺垫' },
  { value: 'balanced', label: '均衡', description: '重点清晰、细节适中（默认）' },
  { value: 'detailed', label: '详尽', description: '全面展开，附带详细说明和举例' },
] as const;

export interface LocalUiPreferences {
  theme: ThemeMode;
  accentColor: AccentColorPreference;
  customAccentColor: string;
  markdownTheme: MarkdownThemeId;
  fontSize: number;
  chatWidth: number;
  sendShortcut: SendShortcut;
  workspaceViewMode: WorkspaceViewMode;
  materialsDrawerOpen: boolean;
}

type WorkspaceSettings = PersonalSettings & Partial<Pick<GlobalSettings,
  'codex_path' | 'acp_adapter_path' | 'lan_access_enabled'>>;

function visibleCapabilities(h: AccountHarness): CapabilitiesResponse {
  const allowed = h.global_enabled && h.personal_enabled && h.available;
  return {
    ...h,
    files: allowed ? h.files ?? undefined : undefined,
    models: allowed ? h.models.map(m => ({ ...m, files: m.files ?? undefined })) : [],
  };
}

export const FONT_SIZE_MIN = 12;
export const FONT_SIZE_MAX = 22;
export const FONT_SIZE_PRESETS = [
  { label: '小', value: 14 },
  { label: '默认', value: 16 },
  { label: '大', value: 18 },
] as const;

export const CHAT_WIDTH_MIN = 560;
export const CHAT_WIDTH_MAX = 1200;
export const CHAT_WIDTH_PRESETS = [
  { label: '紧凑', value: 680 },
  { label: '默认', value: 768 },
  { label: '宽屏', value: 920 },
] as const;

export const DEFAULT_LOCAL_PREFS: LocalUiPreferences = {
  theme: 'dark',
  accentColor: DEFAULT_ACCENT_COLOR,
  customAccentColor: DEFAULT_CUSTOM_ACCENT_HEX,
  markdownTheme: DEFAULT_MARKDOWN_THEME,
  fontSize: FONT_SIZE_PRESETS[1].value,
  chatWidth: CHAT_WIDTH_PRESETS[1].value,
  sendShortcut: 'enter',
  workspaceViewMode: 'single',
  materialsDrawerOpen: false,
};

function readLocalPrefs(raw: string | null): LocalUiPreferences {
  try {
    if (!raw) return { ...DEFAULT_LOCAL_PREFS };
    const parsed = JSON.parse(raw) as Partial<LocalUiPreferences>;
    const normalizedCustom =
      typeof parsed.customAccentColor === 'string'
        ? normalizeHexColor(parsed.customAccentColor)
        : null;
    return {
      theme:
        parsed.theme === 'light' || parsed.theme === 'dark' || parsed.theme === 'system'
          ? parsed.theme
          : DEFAULT_LOCAL_PREFS.theme,
      accentColor: isAccentColorPreference(parsed.accentColor)
        ? parsed.accentColor
        : DEFAULT_LOCAL_PREFS.accentColor,
      customAccentColor: normalizedCustom ?? DEFAULT_LOCAL_PREFS.customAccentColor,
      markdownTheme: isMarkdownThemeId(parsed.markdownTheme)
        ? parsed.markdownTheme
        : DEFAULT_LOCAL_PREFS.markdownTheme,
      fontSize:
        typeof parsed.fontSize === 'number' && Number.isFinite(parsed.fontSize)
          ? clamp(Math.round(parsed.fontSize), FONT_SIZE_MIN, FONT_SIZE_MAX)
          : DEFAULT_LOCAL_PREFS.fontSize,
      chatWidth:
        typeof parsed.chatWidth === 'number' && Number.isFinite(parsed.chatWidth)
          ? clamp(Math.round(parsed.chatWidth), CHAT_WIDTH_MIN, CHAT_WIDTH_MAX)
          : DEFAULT_LOCAL_PREFS.chatWidth,
      sendShortcut:
        parsed.sendShortcut === 'ctrl_enter' || parsed.sendShortcut === 'enter'
          ? parsed.sendShortcut
          : DEFAULT_LOCAL_PREFS.sendShortcut,
      workspaceViewMode:
        parsed.workspaceViewMode === 'dual' || parsed.workspaceViewMode === 'single'
          ? parsed.workspaceViewMode
          : DEFAULT_LOCAL_PREFS.workspaceViewMode,
      materialsDrawerOpen:
        typeof parsed.materialsDrawerOpen === 'boolean'
          ? parsed.materialsDrawerOpen
          : DEFAULT_LOCAL_PREFS.materialsDrawerOpen,
    };
  } catch {
    return { ...DEFAULT_LOCAL_PREFS };
  }
}

export const useSettingsStore = defineStore('settings', () => {
  const device = useDevicePreferences();
  const localPrefs = ref<LocalUiPreferences>(readLocalPrefs(device.preference(uiKey)));
  const accountCapabilities = ref<AccountCapabilities | null>(null);
  const accountSettings = ref<AccountSettings | null>(null);
  const registered = computed(() => new Map(
    accountCapabilities.value?.harnesses.map(item => [item.harness_id, item]),
  ));
  const catalog = computed(() =>
    [...registered.value.values()].map(visibleCapabilities),
  );
  const byId = computed(() => new Map(catalog.value.map(item => [item.harness_id, item])));
  function setCapabilities(data: CapabilitiesResponse | AccountCapabilities) {
    if (device.legacy && 'harness_id' in data) {
      capabilities.value = data;
      return;
    }
    if (!Array.isArray(data.harnesses) ||
        new Set(data.harnesses.map(h => h.harness_id)).size !== data.harnesses.length ||
        data.harnesses.some(h => !('features' in h) || !h.features))
      throw new Error('Harness 列表无效，请刷新后重试。');
    accountCapabilities.value = {harnesses: [...(data as AccountCapabilities).harnesses]};
  }
  function adopt(next: AccountSettings) {
    if (next.preferences_version !== 2 || !Number.isSafeInteger(next.settings_revision))
      throw new Error('页面设置已过期，请先复制保留未发送的内容，再刷新页面。');
    if (accountSettings.value && next.settings_revision < accountSettings.value.settings_revision)
      return;
    accountSettings.value = next;
    // Only shared controls need a common view across the legacy simulator and accounts.
    const { title_config, branch_summary, first_use_confirmed, response_verbosity,
      search_enabled, last_root_harness_id, last_root_combo } = next;
    globalSettings.value = { ...defaultSettings(), title_config, branch_summary,
      first_use_confirmed, response_verbosity, search_enabled, last_root_harness_id, last_root_combo };
  }
  function valid(epoch: number) {
    if (epoch !== lifetime || !device.live()) throw new DOMException('', 'AbortError');
  }
  function reloadPreferences() {
    if (!device.live()) return;
    localPrefs.value = readLocalPrefs(device.preference(uiKey));
    applyLocalPrefsToDom();
  }
  const savedModel = ref<string | null>(null);
  const defaultSettings = (): WorkspaceSettings => ({
    hidden_models: [],
    model: null,
    effort: null,
    auxiliary_model: null,
    auxiliary_effort: null,
    first_use_confirmed: false,
    search_enabled: true,

    response_verbosity: 'balanced',
    ...(device.legacy ? { codex_path: '', acp_adapter_path: '', lan_access_enabled: true } : {}),
  });
  const globalSettings = ref(defaultSettings());
  let lifetime = 0;
  let initVersion = 0;
  const capabilities = ref<CapabilitiesResponse | null>(null);
  const usage = useUsageStore();
  watch(
    () => device.legacy ? capabilities.value?.harnesses : catalog.value,
    (next) => {
      if (!next) return;
      const allowed = next.flatMap(h => h.models.flatMap(m =>
        m.available && m.connection_id ? [h.harness_id + ':' + m.connection_id] : []));
      usage.limitConnectionUsage(new Set(allowed));
    },
    { flush: 'sync' },
  );
  const backups = ref<BackupRecord[]>([]);

  const isInitialized = ref(false);
  const isCheckingConnection = ref(false);
  const savingSince = ref<number>();
  let saves = 0;
  const isSavingSettings = computed(() => savingSince.value !== undefined);
  const isLoadingBackups = ref(false);
  const isCreatingBackup = ref(false);
  const isRestoringBackup = ref(false);

  let mediaQueryList: MediaQueryList | null = null;
  let mediaListener: ((e: MediaQueryListEvent) => void) | null = null;

  const resolvedTheme = computed<'light' | 'dark'>(() => {
    if (localPrefs.value.theme === 'light') return 'light';
    if (localPrefs.value.theme === 'dark') return 'dark';
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }
    return 'light';
  });

  const activeAccentLabel = computed<string>(() => {
    if (localPrefs.value.accentColor === 'custom') {
      return `自定义 ${localPrefs.value.customAccentColor}`;
    }
    const found = ACCENT_PRESETS.find((preset) => preset.id === localPrefs.value.accentColor);
    return found?.label ?? ACCENT_PRESETS[0].label;
  });

  const activeMarkdownThemeLabel = computed<string>(
    () => getMarkdownThemeOption(localPrefs.value.markdownTheme).label,
  );

  function applyLocalPrefsToDom(): void {
    if (typeof document === 'undefined' || !device.live()) return;
    const root = document.documentElement;
    const mode = resolvedTheme.value;
    root.classList.toggle('dark', mode === 'dark');
    rememberCanvas(mode);
    root.setAttribute('data-markdown-theme', localPrefs.value.markdownTheme);
    applyAccentToDom(root, mode, localPrefs.value.accentColor, localPrefs.value.customAccentColor);
    root.style.setProperty('--reading-font-size', `${localPrefs.value.fontSize}px`);
    root.style.setProperty('--reading-max-width', `${localPrefs.value.chatWidth}px`);
  }

  function persistLocalPrefs(): void {
    device.write(uiKey, JSON.stringify(localPrefs.value));
    applyLocalPrefsToDom();
  }

  function bindSystemThemeListener(): void {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    if (mediaQueryList && mediaListener) {
      mediaQueryList.removeEventListener('change', mediaListener);
    }
    mediaQueryList = window.matchMedia('(prefers-color-scheme: dark)');
    mediaListener = () => {
      if (localPrefs.value.theme === 'system') {
        applyLocalPrefsToDom();
      }
    };
    mediaQueryList.addEventListener('change', mediaListener);
  }

  function setTheme(theme: ThemeMode): void {
    localPrefs.value.theme = theme;
    persistLocalPrefs();
  }

  function setAccentColor(accentColor: AccentColorPreference): void {
    localPrefs.value.accentColor = accentColor;
    persistLocalPrefs();
  }

  function setCustomAccentColor(rawHex: string): boolean {
    const normalized = normalizeHexColor(rawHex);
    if (!normalized) return false;
    localPrefs.value.customAccentColor = normalized;
    localPrefs.value.accentColor = 'custom';
    persistLocalPrefs();
    return true;
  }

  function setMarkdownTheme(themeId: MarkdownThemeId): void {
    if (!isMarkdownThemeId(themeId)) return;
    localPrefs.value.markdownTheme = themeId;
    persistLocalPrefs();
  }

  function setFontSize(size: number): void {
    localPrefs.value.fontSize = clamp(Math.round(size), FONT_SIZE_MIN, FONT_SIZE_MAX);
    persistLocalPrefs();
  }

  function setChatWidth(width: number): void {
    localPrefs.value.chatWidth = clamp(Math.round(width), CHAT_WIDTH_MIN, CHAT_WIDTH_MAX);
    persistLocalPrefs();
  }

  function setSendShortcut(shortcut: SendShortcut): void {
    localPrefs.value.sendShortcut = shortcut;
    persistLocalPrefs();
  }

  function setWorkspaceViewMode(mode: WorkspaceViewMode): void {
    localPrefs.value.workspaceViewMode = mode;
    persistLocalPrefs();
  }

  function toggleWorkspaceViewMode(): void {
    setWorkspaceViewMode(localPrefs.value.workspaceViewMode === 'dual' ? 'single' : 'dual');
  }

  function setMaterialsDrawerOpen(open: boolean): void {
    localPrefs.value.materialsDrawerOpen = open;
    persistLocalPrefs();
  }

  function toggleMaterialsDrawer(): void {
    setMaterialsDrawerOpen(!localPrefs.value.materialsDrawerOpen);
  }

  function resetLocalPreferences(): void {
    localPrefs.value = { ...DEFAULT_LOCAL_PREFS };
    persistLocalPrefs();
  }

  // Only the isolated single-user simulator has a top-level provider.
  const activeHarnessId = computed(() => device.legacy ? capabilities.value?.harness_id ?? 'codex' : '');
  const configuredHarnessIds = computed(
    () => device.legacy ? capabilities.value?.harnesses?.map((h) => h.harness_id) ??
      [activeHarnessId.value] : [...registered.value.keys()],
  );
  const availableHarnessIds = computed(() =>
    configuredHarnessIds.value.filter((id) => {
      if (!device.legacy || id === 'antigravity' || id === 'dsh') return modelsFor(id).some(m => m.available);
      if (id !== 'opencode') return true;
      const { model, effort } = defaultsFor(id);
      const cap = modelsFor(id).find((m) => m.id === model);
      return cap?.available && (!cap.supports_effort || cap.efforts.some((e) => e.value === effort));
    }),
  );
  const askableHarnessIds = computed(() =>
    configuredHarnessIds.value.filter((id) => {
      const caps = harness(id);
      if (!device.legacy) return availableHarnessIds.value.includes(id);
      // OpenCode reports credentials per provider and may have a free connection.
      return (
        caps?.connection_status === 'connected' &&
        (id !== 'codex' || caps.auth_status === 'authenticated') &&
        modelsFor(id).some((model) => model.available)
      );
    }),
  );
  const newSessionHarnessId = computed(() => {
    const last = globalSettings.value.last_root_harness_id;
    if (!device.legacy) {
      if (!isInitialized.value) return null;
      if (last) return last;
      const choices = askableHarnessIds.value;
      return choices.length === 1 ? choices[0] : null;
    }
    return last && askableHarnessIds.value.includes(last)
      ? last
      : (askableHarnessIds.value[0] ?? activeHarnessId.value);
  });
  function harness(id?: string | null) {
    if (!device.legacy) return id ? byId.value.get(id) ?? null : null;
    if (!id || id === activeHarnessId.value) return capabilities.value;
    return capabilities.value?.harnesses?.find((h) => h.harness_id === id) ?? null;
  }
  function newSessionCombo(id: string) {
    const last = globalSettings.value;
    if (id && id === last.last_root_harness_id && last.last_root_combo) return last.last_root_combo;
    return defaultsFor(id);
  }
  function defaultsFor(id: string | null) {
    if (!id) return { model: null, effort: null };
    if (!device.legacy) {
      const pref = accountSettings.value?.harness_preferences[id]?.default;
      const caps = harness(id);
      return pref ?? { model: caps?.default_model ?? null, effort: caps?.default_effort ?? null };
    }
    const pref =
      id === activeHarnessId.value
        ? globalSettings.value
        : globalSettings.value.harness_preferences?.[id];
    const caps = harness(id);
    return pref?.model
      ? { model: pref.model, effort: pref.effort ?? (id === 'opencode' ? 'default' : null) }
      : { model: caps?.default_model ?? null, effort: caps?.default_effort ?? null };
  }
  function validateQuestionChoice({harnessId, model, effort}: {
    harnessId: string; model: string | null; effort: string | null;
  }) {
    if (device.legacy) return;
    if (!harnessId) throw new Error('请先选择 Harness。');
    if (needsFirstUseConfirmation.value) throw new Error('请先确认模型和思考强度。');
    const option = modelsFor(harnessId).find(item => item.id === model);
    if (!option || (option.supports_effort ? !option.efforts.some(e => e.value === effort) : effort !== null))
      throw new Error('模型或思考强度不可用，请重新选择。');
  }
  function modelsFor(id?: string | null, purpose: 'ask' | 'manage' | 'title' | 'summary' = 'ask'): ModelCapability[] {
    if (!device.legacy) {
      if (!id) return [];
      const all = harness(id)?.models ?? [];
      if (purpose === 'manage') return all;
      const hidden = new Set(accountSettings.value?.harness_preferences[id]?.hidden_models);
      return all.filter((model) => model.available &&
        (purpose === 'summary' ? model.supports_summary === true :
          !hidden.has(model.id) && (purpose !== 'title' || model.supports_title === true)));
    }
    if (purpose === 'summary' && !['opencode', 'antigravity', 'dsh'].includes(id ?? ''))
      return harness(id)?.models ?? [];
    if (!id || id === activeHarnessId.value) return availableModels.value;
    const prefs = globalSettings.value.harness_preferences?.[id];
    if (id === 'opencode') {
      const shown = prefs?.visible_models;
      return harness(id)?.models.filter((m) => m.connection_id && shown?.[m.connection_id]?.includes(m.id)) ?? [];
    }
    const hidden = prefs?.hidden_models ?? [];
    return harness(id)?.models.filter((m) => !hidden.includes(m.id)) ?? [];
  }
  const allModels = computed<ModelCapability[]>(() => capabilities.value?.models ?? []);
  const hiddenModels = computed(() => new Set(globalSettings.value.hidden_models));
  const availableModels = computed(() => allModels.value.filter((m) => !hiddenModels.value.has(m.id)));
  const harnessDefaultHidden = computed(() => isModelHidden(capabilities.value?.default_model));
  const savedDefaultModel = computed(() => savedModel.value ?? capabilities.value?.default_model);

  function isModelHidden(id: string | null | undefined): boolean {
    return !!id && hiddenModels.value.has(id);
  }

  async function setModelVisible(id: string, visible: boolean) {
    const hidden = new Set(hiddenModels.value);
    if (visible) hidden.delete(id);
    else hidden.add(id);
    await patchGlobalSettings({ hidden_models: [...hidden] });
  }

  const filesCapability = computed(() => capabilities.value?.files ?? null);

  const isFileUploadEnabled = computed<boolean>(() =>
    Boolean(filesCapability.value && filesCapability.value.enabled),
  );

  const selectedModelCapability = computed<ModelCapability | null>(() => {
    const modelId = globalSettings.value.model ?? capabilities.value?.default_model ?? null;
    if (!modelId) return null;
    return availableModels.value.find((m) => m.id === modelId) ?? null;
  });

  const selectedModelFilesCapability = computed(() => selectedModelCapability.value?.files ?? null);

  const needsFirstUseConfirmation = computed<boolean>(
    () => !(accountSettings.value ?? globalSettings.value).first_use_confirmed,
  );

  const hasEffortMismatch = computed<boolean>(() => {
    const cap = selectedModelCapability.value;
    if (!cap || !cap.supports_effort) return false;
    const currentEffort = globalSettings.value.effort;
    if (!currentEffort) return true;
    return !cap.efforts.some((e) => e.value === currentEffort);
  });

  const isSelectedModelUnavailable = computed<boolean>(() => {
    const cap = selectedModelCapability.value;
    if (!cap) return harnessDefaultHidden.value && !globalSettings.value.model;
    return !cap.available;
  });

  const effectiveModelLabel = computed<string>(() => {
    const cap = selectedModelCapability.value;
    if (cap) return cap.label;
    if (globalSettings.value.model) return globalSettings.value.model;
    return '使用 Harness 默认值';
  });

  const effectiveEffortLabel = computed<string>(() => {
    const cap = selectedModelCapability.value;
    if (cap && !cap.supports_effort) return '模型默认';
    if (globalSettings.value.effort) {
      const opt = cap?.efforts.find((e) => e.value === globalSettings.value.effort);
      return opt ? opt.label : globalSettings.value.effort;
    }
    if (!cap) return '使用 Harness 默认值';
    return '请重选思考强度';
  });

  function getModelCapabilityById(modelId: string | null): ModelCapability | null {
    if (!modelId) return null;
    return availableModels.value.find((m) => m.id === modelId) ?? null;
  }

  function isEffortValidForModel(modelId: string | null, effort: string | null): boolean {
    const cap = getModelCapabilityById(modelId);
    if (!cap) return true;
    if (!cap.supports_effort) return true;
    if (!effort) return false;
    return cap.efforts.some((e) => e.value === effort);
  }

  function prefillDefault() {
    if (!device.legacy) return;
    const caps = capabilities.value;
    const current = globalSettings.value;
    if (!current.first_use_confirmed && !current.model && caps?.default_model && !harnessDefaultHidden.value) {
      current.model = caps.default_model;
      current.effort = caps.default_effort;
    }
  }

  async function init(current: () => boolean = () => true): Promise<void> {
    valid(lifetime);
    reloadPreferences();
    bindSystemThemeListener();
    const api = getApiClient();
    const version = ++initVersion;
    const epoch = lifetime;
    const revision = ++refreshRevision;
    if (device.legacy) {
      const [settings, caps] = await Promise.all([api.getSettings(), api.getCapabilities()]);
      if (version !== initVersion || !current()) return;
      valid(epoch);
      savedModel.value = settings.model;
      globalSettings.value = settings;
      if (revision === refreshRevision) setCapabilities(caps);
      prefillDefault();
    } else {
      if (!api.getPersonalSettings || !api.getAccountCapabilities) throw new Error('账号服务不可用');
      const [settings, caps] = await Promise.all([api.getPersonalSettings(), api.getAccountCapabilities()]);
      if (version !== initVersion || !current()) return;
      valid(epoch);
      if (revision === refreshRevision || !accountCapabilities.value) setCapabilities(caps);
      adopt(settings);
    }
    isInitialized.value = true;
  }

  async function refreshSettings() {
    const epoch = lifetime;
    const api = getApiClient();
    if (device.legacy || !api.getPersonalSettings) return;
    valid(epoch);
    const data = await api.getPersonalSettings();
    valid(epoch);
    adopt(data);
  }

  // This is a user-reviewed retry, never an automatic replacement of a newer list.
  const preferenceConflict = shallowRef<{patch: PersonalPatch; origin: AccountSettings}>();
  async function retryPreferences() {
    const edit = preferenceConflict.value;
    if (!edit || !accountSettings.value || isSavingSettings.value) return;
    const byHarness = {...edit.patch.harness_preferences};
    for (const [id, item] of Object.entries(byHarness)) {
      if (!item.hidden_models) continue;
      const before = new Set(edit.origin.harness_preferences[id]?.hidden_models);
      const proposed = new Set(item.hidden_models);
      const current = new Set(accountSettings.value.harness_preferences[id]?.hidden_models);
      for (const model of before) if (!proposed.has(model)) current.delete(model);
      for (const model of proposed) if (!before.has(model)) current.add(model);
      byHarness[id] = {...item, hidden_models: [...current]};
    }
    await savePreferences(edit.patch.harness_preferences
      ? {...edit.patch, harness_preferences: byHarness} : edit.patch);
    if (preferenceConflict.value === edit) preferenceConflict.value = undefined;
  }
  async function savePreferences(patch: PersonalPatch) {
    const epoch = lifetime;
    valid(epoch);
    const api = getApiClient();
    if (!accountSettings.value || !api.patchPersonalSettings) throw new Error('请等待设置加载完成。');
    const origin = accountSettings.value;
    if (++saves === 1) savingSince.value = performance.now();
    try {
      const result = await api.patchPersonalSettings(patch, origin.settings_revision);
      valid(epoch);
      adopt(result);
    } catch (err) {
      valid(epoch);
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await refreshSettings();
        valid(epoch);
        // A first-use confirmation without settings is retried in its composer.
        if (Object.keys(patch).some(field => field !== 'confirm_selection'))
          preferenceConflict.value = {patch, origin};
        throw new Error('设置已在其他页面修改，已加载最新设置，请确认后再保存。');
      }
      throw err;
    } finally {
      if (epoch === lifetime && --saves === 0) savingSince.value = undefined;
    }
  }

  async function confirmChoice(id: string, model: string, effort: string | null) {
    if (!needsFirstUseConfirmation.value) return;
    if (device.legacy) await patchGlobalSettings({ first_use_confirmed: true });
    else await savePreferences({ confirm_selection: { harness_id: id, model, effort } });
  }

  async function patchGlobalSettings(patch: PatchGlobalSettingsRequest): Promise<WorkspaceSettings> {
    if (!device.legacy) {
      if (Object.keys(patch).some(key => ![
        'search_enabled', 'response_verbosity', 'branch_summary', 'title_config',
      ].includes(key))) throw new Error('只能修改自己的设置');
      await savePreferences(patch as PersonalPatch);
      return globalSettings.value;
    }
    const epoch = lifetime;
    valid(epoch);
    if (++saves === 1) savingSince.value = performance.now();
    try {
      const api = getApiClient();
      const updated = await api.patchSettings(patch);
      valid(epoch);
      // 修改展示范围等其他设置时，保留尚待选择有效档位的本地模型。
      const pending = hasEffortMismatch.value && !('model' in patch || 'effort' in patch)
        ? globalSettings.value.model
        : null;
      savedModel.value = updated.model;
      globalSettings.value = pending && !updated.hidden_models.includes(pending)
        ? { ...updated, model: pending, effort: null }
        : updated;
      prefillDefault();
      return updated;
    } finally {
      if (epoch === lifetime && --saves === 0) savingSince.value = undefined;
    }
  }

  async function confirmFirstUse(model?: string | null, effort?: string | null): Promise<WorkspaceSettings> {
    const targetModel = model !== undefined ? model : globalSettings.value.model;
    const targetEffort = effort !== undefined ? effort : globalSettings.value.effort;
    return patchGlobalSettings({
      model: targetModel,
      effort: targetEffort,
      first_use_confirmed: true,
    });
  }

  /**
   * 同步全局默认模型与思考强度（PRD §5.8）：
   * - 切换模型后，若原档位在新模型下不可用，清空 effort 强制用户重选后方可发送；
   * - 若模型不支持调节思考强度，effort 置为 null 并立即同步；
   * - 选定有效组合后立即同步后端全局设置。
   */
  async function selectGlobalModel(modelId: string): Promise<void> {
    const cap = getModelCapabilityById(modelId);
    if (!cap?.available) return;

    if (!cap.supports_effort) {
      await patchGlobalSettings({
        model: modelId,
        effort: null,
        first_use_confirmed: true,
      });
      return;
    }

    const currentEffort = globalSettings.value.effort;
    const stillValid = Boolean(currentEffort && cap.efforts.some((e) => e.value === currentEffort));
    if (stillValid) {
      await patchGlobalSettings({
        model: modelId,
        effort: currentEffort,
        first_use_confirmed: true,
      });
    } else {
      // 原档位不可用：先更新本地所选模型并清空 effort，要求用户重选有效档位
      globalSettings.value = {
        ...globalSettings.value,
        model: modelId,
        effort: null,
      };
    }
  }

  async function selectGlobalEffort(effort: string | null): Promise<void> {
    const modelId = globalSettings.value.model;
    const cap = getModelCapabilityById(modelId);
    if (cap && !cap.supports_effort) return;
    if (cap && effort && !cap.efforts.some((e) => e.value === effort)) return;

    await patchGlobalSettings({
      model: modelId,
      effort,
      first_use_confirmed: true,
    });
  }

  async function selectGlobalCombo(modelId: string | null, effort: string | null): Promise<void> {
    const cap = getModelCapabilityById(modelId);
    if (cap && !cap.supports_effort) {
      await patchGlobalSettings({
        model: modelId,
        effort: null,
        first_use_confirmed: true,
      });
      return;
    }
    if (cap && effort && !cap.efforts.some((e) => e.value === effort)) {
      globalSettings.value = {
        ...globalSettings.value,
        model: modelId,
        effort: null,
      };
      return;
    }
    await patchGlobalSettings({
      model: modelId,
      effort,
      first_use_confirmed: true,
    });
  }

  async function useHarnessDefaultCombo(): Promise<WorkspaceSettings> {
    if (harnessDefaultHidden.value) throw new Error('请先在 Codex 设置中勾选 Harness 默认模型。');
    const defaultModel = capabilities.value?.default_model ?? null;
    const defaultEffort = capabilities.value?.default_effort ?? null;
    return patchGlobalSettings({
      model: defaultModel,
      effort: defaultEffort,
      first_use_confirmed: true,
    });
  }

  async function setSearchEnabled(enabled: boolean): Promise<WorkspaceSettings> {
    return patchGlobalSettings({ search_enabled: enabled });
  }

  async function setResponseVerbosity(verbosity: ResponseVerbosity): Promise<WorkspaceSettings> {
    return patchGlobalSettings({ response_verbosity: verbosity });
  }

  async function setLanAccessEnabled(enabled: boolean): Promise<WorkspaceSettings> {
    return patchGlobalSettings({ lan_access_enabled: enabled });
  }

  async function resetGlobalSettingsToDefault(): Promise<WorkspaceSettings> {
    if (!device.legacy) {
      const resettable = catalog.value.filter(h => h.default_model &&
        modelsFor(h.harness_id).some(m => m.id === h.default_model));
      await savePreferences({
        harness_preferences: Object.fromEntries(resettable.map(h => [h.harness_id, { default: null }])),
        title_config: null, search_enabled: true, response_verbosity: 'balanced',
      });
      return globalSettings.value;
    }
    const defaultModel = capabilities.value?.default_model ?? null;
    const defaultEffort = capabilities.value?.default_effort ?? null;
    return patchGlobalSettings({
      ...(!harnessDefaultHidden.value && defaultModel ? { model: defaultModel, effort: defaultEffort } : {}),
      title_config: null,
      search_enabled: true,
      response_verbosity: 'balanced',
    });
  }

  const loginPending = ref(false);
  const loginUrl = ref<string | null>(null);
  const loginCode = ref<string | null>(null);
  const loginMessage = ref('');
  const reusingHostLogin = ref(false);
  let loginAttempt = 0;

  const signingOut = ref(false);

  async function logoutCodex() {
    if (!device.legacy) return;
    if (signingOut.value || loginPending.value || isCheckingConnection.value || reusingHostLogin.value) return;
    signingOut.value = true;
    try {
      capabilities.value = await getApiClient().logoutCodex();
      loginMessage.value = '';
      useUsageStore().resetAll();
      pushToast('已退出 Codex', { variant: 'success' });
    } catch (err) {
      const busy = err instanceof ApiError && err.code === 'BRANCH_BUSY';
      pushToast(busy ? '还有任务正在进行，请完成后再退出登录。' : '退出失败，请重新检测后重试。', {
        variant: 'danger',
      });
    } finally {
      signingOut.value = false;
    }
  }

  async function reuseHostCodexLogin(): Promise<CapabilitiesResponse | null> {
    if (!device.legacy) return null;
    if (reusingHostLogin.value || loginPending.value || signingOut.value || isCheckingConnection.value) {
      return capabilities.value;
    }
    reusingHostLogin.value = true;
    loginMessage.value = '';
    try {
      const res = await getApiClient().reuseHostLogin();
      capabilities.value = res;
      if (res.auth_status === 'authenticated') {
        prefillDefault();
        pushToast('已使用本机 Codex 登录', { variant: 'success' });
      } else {
        loginMessage.value = res.connection_message || '本机 Codex 登录已失效，请重新独立登录。';
      }
      return res;
    } catch (err) {
      loginMessage.value = err instanceof Error ? err.message : '复用本机登录失败，请重试或重新独立登录。';
      pushToast(loginMessage.value, { variant: 'danger' });
      return null;
    } finally {
      reusingHostLogin.value = false;
    }
  }

  async function cancelLogin() {
    if (!device.legacy) return;
    loginAttempt++;
    loginUrl.value = null;
    loginCode.value = null;
    try {
      await getApiClient().codexLogin('cancel');
      loginMessage.value = '';
    } catch {
      loginMessage.value = '无法取消登录，请检查服务是否正在运行。';
    } finally {
      loginPending.value = false;
    }
  }

  async function startLogin() {
    if (!device.legacy) return;
    if (loginPending.value || isCheckingConnection.value || reusingHostLogin.value) return;
    loginPending.value = true;
    loginMessage.value = '';
    const attempt = ++loginAttempt;
    const api = getApiClient();
    let openedUrl = false;
    try {
      let status = await api.codexLogin('start');
      while (attempt === loginAttempt && status.state === 'pending') {
        loginUrl.value = status.url;
        loginCode.value = status.code ?? null;
        if (status.url && !status.code && !openedUrl) {
          openedUrl = true;
          if (typeof window !== 'undefined' && typeof window.open === 'function') {
            try {
              window.open(status.url, '_blank', 'noopener,noreferrer');
            } catch {
              // 忽略浏览器弹窗拦截，页面仍保留手动打开链接
            }
          }
        }
        await new Promise((resolve) => setTimeout(resolve, status.url ? 1500 : 500));
        if (attempt !== loginAttempt) return;
        status = await api.codexLogin('status');
      }
      if (attempt !== loginAttempt) return;
      loginUrl.value = null;
      loginCode.value = null;
      if (status.state !== 'complete') {
        loginMessage.value = status.state === 'expired'
          ? '登录已超时，请重新登录。'
          : '登录未完成，请关闭其他 Codex 登录窗口后重试。';
        return;
      }
      const caps = await recheckConnection();
      if ('auth_status' in caps && caps.auth_status === 'authenticated' && caps.connection_status === 'connected') {
        pushToast('Codex 已登录', { variant: 'success' });
      } else {
        loginMessage.value = '暂未确认登录，请重新检测。';
      }
    } catch {
      loginMessage.value = '检测登录状态失败，请检查服务运行状态后重试。';
    } finally {
      if (attempt === loginAttempt) {
        loginPending.value = false;
        loginUrl.value = null;
        loginCode.value = null;
      }
    }
  }

  let refreshRevision = 0;
  async function refreshCapabilities() {
    const revision = ++refreshRevision;
    const api = getApiClient();
    const epoch = lifetime;
    valid(epoch);
    if (!device.legacy && !api.getAccountCapabilities) throw new Error('账号服务不可用');
    const res = device.legacy ? await api.getCapabilities() : await api.getAccountCapabilities!();
    valid(epoch);
    if (revision === refreshRevision) {
      setCapabilities(res);
      prefillDefault();
    }
    return res;
  }

  async function recheckConnection(id?: string) {
    isCheckingConnection.value = true;
    try {
      if (!device.legacy) return await refreshCapabilities();
      if (id === 'dsh') {
        await manageDsh({ action: 'check' });
        return await refreshCapabilities();
      }
      if (id === 'antigravity') {
        await manageAntigravity({ action: 'check' });
        return await refreshCapabilities();
      }
      if (id === 'opencode') {
        const api = getApiClient();
        if ((await api.opencode({ action: 'status' })).local) await api.opencode({ action: 'check' });
        return await refreshCapabilities();
      }
      const res = await getApiClient().checkConnection();
      capabilities.value = res;
      loginMessage.value = '';
      prefillDefault();
      return res;
    } finally {
      isCheckingConnection.value = false;
    }
  }

  async function loadBackups(): Promise<BackupRecord[]> {
    isLoadingBackups.value = true;
    try {
      const epoch = lifetime;
      valid(epoch);
      const list = await getApiClient().listBackups();
      valid(epoch);
      backups.value = list;
      return list;
    } finally {
      isLoadingBackups.value = false;
    }
  }

  async function createBackup(): Promise<BackupRecord> {
    isCreatingBackup.value = true;
    try {
      const epoch = lifetime;
      valid(epoch);
      const created = await getApiClient().createBackup();
      valid(epoch);
      backups.value = [created, ...backups.value.filter((b) => b.id !== created.id)];
      return created;
    } finally {
      isCreatingBackup.value = false;
    }
  }

  async function restoreBackup(backupId: string): Promise<void> {
    isRestoringBackup.value = true;
    try {
      const epoch = lifetime;
      valid(epoch);
      await getApiClient().restoreBackup(backupId, { confirm: true });
      valid(epoch);
      if (!device.legacy) return reloadLibrary();
      await init();
      await loadBackups();
    } finally {
      isRestoringBackup.value = false;
    }
  }

  function resetBackendCache(): void {
    lifetime++;
    initVersion++;
    refreshRevision++;
    loginAttempt++;
    saves = 0;
    savingSince.value = undefined;
    loginUrl.value = loginCode.value = null;
    loginMessage.value = '';
    loginPending.value = signingOut.value = reusingHostLogin.value = false;
    isCheckingConnection.value = isLoadingBackups.value = isCreatingBackup.value = isRestoringBackup.value = false;
    if (mediaQueryList && mediaListener) mediaQueryList.removeEventListener('change', mediaListener);
    mediaQueryList = mediaListener = null;
    localPrefs.value = { ...DEFAULT_LOCAL_PREFS };
    if (typeof document !== 'undefined') {
      const root = document.documentElement;
      root.classList.remove('dark');
      root.removeAttribute('data-accent');
      root.removeAttribute('data-markdown-theme');
      for (const key of [...ACCENT_CSS_VARS, '--reading-font-size','--reading-max-width'])
        root.style.removeProperty(key);
    }
    accountCapabilities.value = null;
    accountSettings.value = null;
    preferenceConflict.value = undefined;
    capabilities.value = null;
    globalSettings.value = defaultSettings();
    savedModel.value = null;
    isInitialized.value = false;
    backups.value = [];
  }

  return {
    localPrefs,
    reloadPreferences,
    accountCapabilities,
    accountSettings,
    registered,
    refreshSettings,
    savePreferences,
    preferenceConflict,
    retryPreferences,
    confirmChoice,
    resolvedTheme,
    activeAccentLabel,
    activeMarkdownThemeLabel,
    globalSettings,
    capabilities,
    backups,
    isInitialized,
    isCheckingConnection,
    signingOut,
    logoutCodex,
    loginPending,
    loginMessage,
    loginUrl,
    loginCode,
    reusingHostLogin,
    reuseHostCodexLogin,
    startLogin,
    cancelLogin,
    isSavingSettings,
    savingSince,
    isLoadingBackups,
    isCreatingBackup,
    isRestoringBackup,
    activeHarnessId,
    configuredHarnessIds,
    availableHarnessIds,
    askableHarnessIds,
    newSessionHarnessId,
    newSessionCombo,
    refreshCapabilities,
    harness,
    defaultsFor,
    modelsFor,
    validateQuestionChoice,
    allModels,
    availableModels,
    savedDefaultModel,
    isModelHidden,
    harnessDefaultHidden,
    setModelVisible,
    filesCapability,
    isFileUploadEnabled,
    selectedModelCapability,
    selectedModelFilesCapability,
    needsFirstUseConfirmation,
    hasEffortMismatch,
    isSelectedModelUnavailable,
    effectiveModelLabel,
    effectiveEffortLabel,
    applyLocalPrefsToDom,
    setTheme,
    setAccentColor,
    setCustomAccentColor,
    setMarkdownTheme,
    setFontSize,
    setChatWidth,
    setSendShortcut,
    setWorkspaceViewMode,
    toggleWorkspaceViewMode,
    setMaterialsDrawerOpen,
    toggleMaterialsDrawer,
    resetLocalPreferences,
    getModelCapabilityById,
    isEffortValidForModel,
    init,
    patchGlobalSettings,
    confirmFirstUse,
    selectGlobalModel,
    selectGlobalEffort,
    selectGlobalCombo,
    useHarnessDefaultCombo,
    setSearchEnabled,
    setResponseVerbosity,
    setLanAccessEnabled,
    resetGlobalSettingsToDefault,
    recheckConnection,
    loadBackups,
    createBackup,
    restoreBackup,
    resetBackendCache,
  };
});
