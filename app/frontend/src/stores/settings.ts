import {onScopeDispose} from 'vue'
import {endpointFor,pageAppearance} from '@/remote/scope'
import { getActivePinia } from 'pinia';
import { computed, ref, shallowRef, watch } from 'vue';
import { defineStore } from 'pinia';
import { rememberCanvas } from '@/lib/canvas';
import { ApiError } from '@/api/errors';
import { recoverRead } from '@/lib/readRecovery';
import { pushToast } from '@/lib/toast';
import { uiKey, useDevicePreferences } from '@/lib/devicePreferences';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { useAuthStore, type SpeechAction, type SpeechModel } from './auth';
import { useUsageStore } from './usage';
import { useProjectStore } from './project';
import { getApiClient, type WorkspaceReads } from '@/api/transport';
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
  isMarkdownThemeId,
  type MarkdownThemeId,
} from '@/lib/markdownTheme';
import { clamp } from '@/lib/utils';
import type {
  AccountCapabilities,
  AccountHarness,
  ModelQuery,
  AccountSettings,
  PersonalPatch,
  BackupRecord,
  CapabilitiesResponse,
  ModelCapability,
  ResponseVerbosity,
} from '@/types/api';

export type ThemeMode = 'light' | 'dark' | 'system';
export type SendShortcut = 'enter' | 'ctrl_enter';
export type WorkspaceViewMode = 'single' | 'dual';
export { ACCENT_PRESETS, type AccentColorPreference, type AccentPresetId } from '@/lib/accentTheme';
export {
  MARKDOWN_THEMES,
  type MarkdownThemeId,
  type MarkdownThemeOption,
} from '@/lib/markdownTheme';
export type { ResponseVerbosity } from '@/types/api';

export { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';

export interface LocalUiPreferences {
  theme: ThemeMode;
  accentColor: AccentColorPreference;
  customAccentColor: string;
  markdownTheme: MarkdownThemeId;
  fontSize: number;
  chatWidth: number;
  sendShortcut: SendShortcut;
  defaultSteer: boolean;
  workspaceViewMode: WorkspaceViewMode;
  materialsDrawerOpen: boolean;
}

type WorkspaceSettings = Omit<
  AccountSettings,
  'harness_preferences' | 'settings_revision' | 'preferences_version'
>;

function visibleCapabilities(h: AccountHarness): CapabilitiesResponse {
  const allowed = h.personal_enabled && h.available;
  return {
    ...h,
    files: allowed ? (h.files ?? undefined) : undefined,
    models: allowed
      ? h.models.map((m) => ({
          ...m,
          files: m.files ?? undefined,
          label: m.catalog_status === 'unconfirmed' ? m.label + '（未确认）' : m.label,
        }))
      : [],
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
  defaultSteer: true,
  workspaceViewMode: 'single',
  materialsDrawerOpen: false,
};

export function readLocalPrefs(raw: string | null): LocalUiPreferences {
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
      defaultSteer:
        typeof parsed.defaultSteer === 'boolean' ? parsed.defaultSteer : DEFAULT_LOCAL_PREFS.defaultSteer,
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
  const pinia=getActivePinia();
  const device = useDevicePreferences(pinia);
  const endpoint=endpointFor(pinia)
  const shared=endpoint?.appearance??(pinia?pageAppearance.get(pinia):undefined)
  const initialPrefs=()=>{
    const local=readLocalPrefs(device.read(uiKey))
    if(!shared?.read())return local
    const {theme,accentColor,customAccentColor,markdownTheme,fontSize,chatWidth}=readLocalPrefs(shared.read())
    return {...local,theme,accentColor,customAccentColor,markdownTheme,fontSize,chatWidth}
  }
  const localPrefs = ref<LocalUiPreferences>(initialPrefs());
  if(shared)onScopeDispose(shared.subscribe(next=>{Object.assign(localPrefs.value,next);applyLocalPrefsToDom()}))

  const accountCapabilities = ref<AccountCapabilities | null>(null);
  const accountSettings = ref<AccountSettings | null>(null);
  const auth = useAuthStore(pinia);
  const speechModel = ref<SpeechModel>();
  const localSpeech = computed(() => {
    const view = auth.view;
    return !endpoint && view?.state === 'authenticated' && view.entry === 'local' && view.user.role !== 'demo';
  });
  const voiceEnabled = computed(() => {
    if (!localSpeech.value) return false;
    // The directory can render the composer before settings and capabilities arrive.
    const hint = useProjectStore(pinia).voiceHint;
    const prefs = accountSettings.value;
    const ready = speechModel.value ? speechModel.value.state === 'ready' : hint?.ready;
    if (!ready) return false;
    if (hint && (!prefs || hint.settings_revision > prefs.settings_revision)) return hint.enabled;
    return prefs?.voice_input !== false;
  });
  let speechGeneration = 0;
  let speechBusy = false;
  let speechTimer: number | undefined;
  async function updateSpeechModel(action?: SpeechAction) {
    if (speechBusy || auth.masked || !device.live() || !localSpeech.value) return;
    window.clearTimeout(speechTimer);
    const generation = ++speechGeneration;
    speechBusy = !!action;
    const current = () => generation === speechGeneration && device.live();
    try {
      const result = action
        ? await auth.client.speechModel(action)
        : await recoverRead(() => auth.client.speechModel(), () => current() && !auth.masked);
      if (current()) speechModel.value = result;
    } catch (error) {
      if (action) throw error;
    } finally {
      if (current()) {
        speechBusy = false;
        // Keep following an installation after the settings page closes.
        if (speechModel.value?.state === 'downloading')
          speechTimer = window.setTimeout(() => updateSpeechModel(), 1000);
      }
    }
  }
  const preferSteer = computed(
    () => localPrefs.value.defaultSteer && accountCapabilities.value?.queue_prefer_steer === true,
  );
  const registered = computed(
    () => new Map(accountCapabilities.value?.harnesses.map((item) => [item.harness_id, item])),
  );
  const catalog = computed(() => [...registered.value.values()].map(visibleCapabilities));
  const byId = computed(() => new Map(catalog.value.map((item) => [item.harness_id, item])));
  function setCapabilities(data: AccountCapabilities) {
    if (
      !Array.isArray(data.harnesses) ||
      new Set(data.harnesses.map((h) => h.harness_id)).size !== data.harnesses.length ||
      data.harnesses.some((h) => !('features' in h) || !h.features)
    )
      throw new Error('Harness 列表无效，请刷新后重试。');
    // A same-revision notification must not collapse a list the user has scrolled.
    const harnesses = data.harnesses.map((entry) => {
      const previous = registered.value.get(entry.harness_id);
      if (
        !previous?.catalog ||
        !entry.catalog ||
        entry.catalog.complete ||
        previous.catalog.revision !== entry.catalog.revision
      )
        return entry;
      const refreshed = new Map(entry.models.map((model) => [model.id, model]));
      return {
        ...entry,
        models: previous.models.map((model) => refreshed.get(model.id) ?? model),
        catalog: previous.catalog,
      };
    });
    accountCapabilities.value = {
      queue_prefer_steer: data.queue_prefer_steer,
      native_enabled: data.native_enabled,
      settings_previews: data.settings_previews,
      harnesses,
    };
    for (const h of harnesses) void resolveModels(h.harness_id, ...h.models.map(m => m.equivalent_model).filter(Boolean).slice(0, 200));
    restoreChoices();
  }
  function adopt(next: AccountSettings) {
    if (next.preferences_version !== 2 || !Number.isSafeInteger(next.settings_revision))
      throw new Error('页面设置已过期，请先复制保留未发送的内容，再刷新页面。');
    if (accountSettings.value && next.settings_revision < accountSettings.value.settings_revision)
      return;
    accountSettings.value = next;
    restoreChoices();
  }
  function valid(epoch: number) {
    if (epoch !== lifetime || !device.live()) throw new DOMException('', 'AbortError');
  }
  function reloadPreferences() {
    if (!device.live()) return;
    localPrefs.value=initialPrefs()
    applyLocalPrefsToDom();
  }
  const defaultSettings = (): WorkspaceSettings => ({
    last_root_harness_id: null,
    last_root_combo: null,
    title_config: null,
    branch_summary: null,
    first_use_confirmed: false,
    search_enabled: true,
    approval_mode: 'auto',
    response_verbosity: 'default',
  });
  const globalSettings = computed<WorkspaceSettings>(
    () => accountSettings.value ?? defaultSettings(),
  );
  let lifetime = 0;
  let initVersion = 0;
  const usage = useUsageStore(pinia);
  watch(
    () => catalog.value,
    (next) => {
      if (!next) return;
      const allowed = next.flatMap((h) =>
        h.models.flatMap((m) =>
          m.available && m.connection_id ? [h.harness_id + ':' + m.connection_id] : [],
        ),
      );
      const pools = next.flatMap((h) =>
        h.models.flatMap((m) => (m.available && m.pool_id ? [m.pool_id] : [])),
      );
      usage.limitConnectionUsage(new Set(allowed), new Set(pools));
    },
    { flush: 'sync' },
  );
  const backups = ref<BackupRecord[]>([]);

  const isInitialized = ref(false);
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
    shared?.set(localPrefs.value)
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

  function setDefaultSteer(enabled: boolean): void {
    localPrefs.value.defaultSteer = enabled;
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

  const development = computed(() => !!useProjectStore(pinia).current?.development);
  const nativeAvailable = (id: string) =>
    development.value && registered.value.get(id)?.development_available;
  const configuredHarnessIds = computed(() => [...registered.value.keys()]);
  function askableFor(isDevelopment: boolean) {
    return configuredHarnessIds.value.filter((id) =>
      (!isDevelopment || registered.value.get(id)?.development_available) &&
      (modelsFor(id, 'ask', isDevelopment).length || byId.value.get(id)?.catalog?.next_cursor),
    );
  }
  const availableHarnessIds = computed(() => askableFor(development.value));
  const askableHarnessIds = availableHarnessIds;
  let choiceWrites = Promise.resolve();
  function rememberChoice(
    choice: { harnessId: string; model: string | null; effort: string | null },
    pid?: string,
  ) {
    const epoch = lifetime;
    const project_id = pid ?? targetProject()?.id ?? 'chats';
    const { harnessId: harness_id, model, effort } = choice;
    const rememberModel = model && model !== '@native' && !model.startsWith('@native/') &&
      harness(harness_id)?.models.find((item) => item.id === model)?.catalog_status !== 'unconfirmed';
    const patch = { composer_choice: { project_id, harness_id, model, effort } };
    const write = choiceWrites.then(async () => {
      valid(epoch);
      const api = getApiClient(pinia);
      for (let attempt = 0; ; attempt++) {
        if (!accountSettings.value) throw new Error('设置尚未加载');
        try {
          const result = await api.patchPersonalSettings(patch, accountSettings.value.settings_revision);
          valid(epoch);
          adopt(result);
          const project = targetProject(project_id);
          if (project && project_id !== 'chats' && project_id !== 'archived-chats') {
            const by_harness = { ...project.question_choices?.by_harness };
            if (model && rememberModel) by_harness[harness_id] = { model, effort };
            project.question_choices = { last_harness_id: harness_id, by_harness };
          }
          return;
        } catch (err) {
          if (attempt || !(err instanceof ApiError && err.code === 'REVISION_CONFLICT')) throw err;
          await refreshSettings();
          valid(epoch);
        }
      }
    });
    choiceWrites = write.catch(() => {});
    return write;
  }

  function targetProject(pid?: string) {
    const store = useProjectStore(pinia);
    return pid === undefined ? store.current : store.projects.find((p) => p.id === pid);
  }
  function sessionHarness(pid?: string) {
    const project = targetProject(pid);
    const last = project?.question_choices?.last_harness_id ?? globalSettings.value.last_root_harness_id;
    if (last) return last;
    if (!isInitialized.value) return null;
    const choices = askableFor(!!project?.development);
    // Older accounts could confirm a default in settings before opening a chat.
    const remembered = choices.filter(
      (id) => accountSettings.value?.harness_preferences[id]?.default,
    );
    if (remembered.length === 1) return remembered[0];
    return choices.length === 1 ? choices[0] : null;
  }
  const newSessionHarnessId = computed(() => sessionHarness());
  function harness(id?: string | null) {
    if (!id) return null;
    const caps = byId.value.get(id);
    if (!caps) return null;
    if (nativeAvailable(id))
      return { ...caps, files: registered.value.get(id)?.development_files ?? caps.files };
    return caps;
  }
  const requests = new Map<string, Promise<boolean>>();
  async function queryModels(id: string, query: ModelQuery, accept: () => boolean = () => true) {
    const before = registered.value.get(id);
    if (!before?.catalog) return;
    const epoch = lifetime;
    const revision = before.catalog.revision;
    const current = () =>
      accept() && epoch === lifetime && registered.value.get(id)?.catalog?.revision === revision;
    try {
      const data = await getApiClient(pinia).queryModels(id, query);
      if (!current()) return;
      if (revision !== data.catalog.revision) {
        await refreshCapabilities();
        return;
      }
      const target = registered.value.get(id)!;
      const known = new Set(target.models.map((m) => m.id));
      target.models.push(...data.models.filter((m) => !known.has(m.id)));
      if (!query.ids) void resolveModels(id, ...data.models.map(m => m.equivalent_model));
      if (
        !query.q && !query.ids && !query.recover &&
        (query.cursor ?? null) === target.catalog?.next_cursor
      )
        target.catalog = data.catalog;
      return data;
    } catch (error) {
      if (!current()) return;
      if (error instanceof ApiError && error.code === 'CATALOG_CHANGED') {
        await refreshCapabilities();
        return;
      }
      throw error;
    }
  }

  function resolveModels(id?: string | null, ...ids: (string | null | undefined)[]) {
    if (!id) return;
    const target = registered.value.get(id);
    if (!target?.catalog || target.catalog.complete) return;
    const known = new Set(target.models.map((m) => m.id));
    known.add('@native');
    const missing = [
      ...new Set(ids.filter((value): value is string => !!value && !known.has(value))),
    ];
    if (!missing.length) return;
    const key = JSON.stringify([lifetime, id, target.catalog.revision, missing]);
    const pending = requests.get(key);
    if (pending) return pending;
    // Keep the selected ID and draft while an off-page lookup is pending.
    const work = queryModels(id, { ids: missing })
      .then(
        (data) => !!data,
        () => false,
      )
      .finally(() => requests.delete(key));
    requests.set(key, work);
    return work;
  }

  // Visible sidebar rows share the owning workspace's paged catalog.
  const sidebarLookups = new Map<AccountHarness, Set<string>>();
  function requestSidebarModel(entry: AccountHarness, selector: string) {
    if (!entry.catalog || entry.catalog.complete || !entry.available || !entry.personal_enabled) return;
    if (selector.startsWith('@native') || selector.length > 1024 || /\s/.test(selector)) return;
    const pending = sidebarLookups.get(entry);
    if (pending) {
      pending.add(selector);
      return;
    }
    const ids = new Set([selector]);
    sidebarLookups.set(entry, ids);
    queueMicrotask(() => {
      sidebarLookups.delete(entry);
      if (registered.value.get(entry.harness_id) !== entry || !device.live()) return;
      const batch = [...ids];
      for (let i = 0; i < batch.length; i += 200)
        void resolveModels(entry.harness_id, ...batch.slice(i, i + 200));
    });
  }

  function restoreChoices() {
    const config = accountSettings.value;
    if (!config) return;
    for (const [id, entry] of registered.value) {
      void resolveModels(
        id,
        entry.default_model,
        config.harness_preferences[id]?.default?.model,
        config.last_root_harness_id === id && !config.harness_preferences[id]?.default
          ? config.last_root_combo?.model
          : null,
        config.title_config?.harness_id === id ? config.title_config.model : null,
        config.branch_summary?.harness_id === id ? config.branch_summary.model : null,
        config.configuration_model?.harness_id === id ? config.configuration_model.model : null,
      );
    }
  }

  function newSessionCombo(id: string, pid?: string) {
    const projectChoice = targetProject(pid)?.question_choices?.by_harness[id];
    if (projectChoice) return projectChoice;
    // The per-Harness choice may have changed since the last root question.
    const choice = accountSettings.value?.harness_preferences[id]?.default;
    if (choice) return choice;
    const last = globalSettings.value;
    if (id && id === last.last_root_harness_id && last.last_root_combo) {
      return last.last_root_combo;
    }
    return defaultsFor(id);
  }
  function defaultsFor(id: string | null) {
    if (!id) return { model: null, effort: null };
    const pref = accountSettings.value?.harness_preferences[id]?.default;
    const caps = harness(id);
    return pref ?? { model: caps?.default_model ?? null, effort: caps?.default_effort ?? null };
  }
  function requireQuestionSelection({ harnessId, model }: {
    harnessId: string;
    model: string | null;
  }) {
    if (!harnessId) throw new Error('请先选择 Harness。');
    if (!model) throw new Error('请先选择模型。');
  }
  function modelsFor(
    id?: string | null,
    purpose: 'ask' | 'manage' | 'title' | 'summary' | 'configuration' = 'ask',
    isDevelopment = development.value,
  ): ModelCapability[] {
    if (!id) return [];
    const all = harness(id)?.models ?? [];
    if (purpose === 'ask' && isDevelopment && !registered.value.get(id)?.development_available)
      return [];
    if (purpose === 'manage') return all;
    const hidden = new Set(accountSettings.value?.harness_preferences[id]?.hidden_models);
    return all.filter((model) => {
      if (!model.available) return false;
      if (purpose === 'title') return model.supports_title === true;
      if (purpose === 'summary') return model.supports_summary === true;
      return !hidden.has(model.id);
    });
  }
  const filesCapability = computed(() => catalog.value.find((h) => h.files)?.files ?? null);
  const needsFirstUseConfirmation = computed(
    () => !globalSettings.value.first_use_confirmed && !globalSettings.value.last_root_harness_id,
  );

  async function init(current: () => boolean = () => true, initial?: WorkspaceReads): Promise<void> {
    valid(lifetime);
    reloadPreferences();
    bindSystemThemeListener();
    const api = getApiClient(pinia);
    const version = ++initVersion;
    const epoch = lifetime;
    const revision = ++refreshRevision;
    const personal = (initial?.settings ?? api.getPersonalSettings()).then((data) => {
      if (version !== initVersion || !current()) return;
      valid(epoch);
      adopt(data);
    });
    const [, caps] = await Promise.all([
      personal,
      initial?.capabilities ?? api.getAccountCapabilities(),
    ]);
    if (version !== initVersion || !current()) return;
    valid(epoch);
    if (revision === refreshRevision || !accountCapabilities.value) setCapabilities(caps);
    isInitialized.value = true;
  }

  const scanning = new Set<string>();
  async function syncNative(id?: string, exclude?: string) {
    if (!accountCapabilities.value?.native_enabled) return;
    if (auth.view?.state !== 'authenticated' || auth.view.user.role !== 'admin') return;
    const epoch = lifetime;
    const client = auth.client.admin;
    const ids = [...registered.value.values()].filter((h) =>
      h.personal_enabled && h.harness_id !== 'fake' && h.harness_id !== exclude &&
      (!id || h.harness_id === id) && !scanning.has(h.harness_id),
    ).map((h) => h.harness_id);
    if (!ids.length) return;
    // An unavailable provider cannot block loading the rest of the workspace.
    await Promise.allSettled(ids.map(async (h) => {
      scanning.add(h);
      try {
        await client.nativeRefresh(h);
        valid(epoch);
        await refreshCapabilities();
      } finally {
        scanning.delete(h);
      }
    }));
  }

  async function refreshSettings() {
    const epoch = lifetime;
    const api = getApiClient(pinia);
    valid(epoch);
    const data = await api.getPersonalSettings();
    valid(epoch);
    adopt(data);
  }

  // A replay or a concurrent edit may have left a different server choice.
  // Reuse unchanged settings on ordinary follow-ups, never patch from a receipt.
  let refreshingChoices = 0;
  function refreshAfterQuestion(id: string, model: string | null, effort: string | null, root = false) {
    if (development.value) return;
    const choice = accountSettings.value?.harness_preferences[id]?.default;
    if (!root && !needsFirstUseConfirmation.value && !refreshingChoices && choice?.model === model && choice?.effort === effort) return;
    const epoch = lifetime;
    refreshingChoices++;
    void refreshSettings()
      .catch(() => {
        if (epoch === lifetime && device.live())
          pushToast('问题已发送，但暂时没能刷新默认模型。', { variant: 'warning' });
      })
      .finally(() => {
        if (epoch === lifetime) refreshingChoices--;
      });
  }

  // This is a user-reviewed retry, never an automatic replacement of a newer list.
  const preferenceConflict = shallowRef<{ patch: PersonalPatch; origin: AccountSettings }>();
  async function retryPreferences() {
    const edit = preferenceConflict.value;
    if (!edit || !accountSettings.value || isSavingSettings.value) return;
    const byHarness = { ...edit.patch.harness_preferences };
    for (const [id, item] of Object.entries(byHarness)) {
      if (!item.hidden_models) continue;
      const before = new Set(edit.origin.harness_preferences[id]?.hidden_models);
      const proposed = new Set(item.hidden_models);
      const current = new Set(accountSettings.value.harness_preferences[id]?.hidden_models);
      for (const model of before) if (!proposed.has(model)) current.delete(model);
      for (const model of proposed) if (!before.has(model)) current.add(model);
      byHarness[id] = { ...item, hidden_models: [...current] };
    }
    await savePreferences(
      edit.patch.harness_preferences
        ? { ...edit.patch, harness_preferences: byHarness }
        : edit.patch,
    );
    if (preferenceConflict.value === edit) preferenceConflict.value = undefined;
  }
  async function savePreferences(patch: PersonalPatch) {
    const epoch = lifetime;
    valid(epoch);
    const api = getApiClient(pinia);
    if (!accountSettings.value) throw new Error('请等待设置加载完成。');
    const origin = accountSettings.value;
    if (++saves === 1) savingSince.value = performance.now();
    try {
      const result = await api.patchPersonalSettings(patch, origin.settings_revision);
      valid(epoch);
      adopt(result);
    } catch (err) {
      valid(epoch);
      if (patch.approval_mode && !(err instanceof ApiError && err.code === 'REVISION_CONFLICT')) {
        // The write may have succeeded despite a lost response. Never replay it.
        await refreshSettings().catch(() => {});
        valid(epoch);
        if (Object.keys(patch).length === 1 &&
            accountSettings.value?.approval_mode === patch.approval_mode) return;
      }
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await refreshSettings();
        valid(epoch);
        // The first-use page keeps its own pending selection.
        if (!patch.confirm_selection)
          preferenceConflict.value = { patch, origin };
        throw new Error('设置已在其他页面修改，已加载最新设置，请确认后再保存。');
      }
      throw err;
    } finally {
      if (epoch === lifetime && --saves === 0) savingSince.value = undefined;
    }
  }

  async function confirmChoice(id: string, model: string, effort: string | null) {
    if (!needsFirstUseConfirmation.value) return;
    const choice = { model, effort };
    await savePreferences({
      harness_preferences: { [id]: { default: choice } },
      confirm_selection: { harness_id: id, ...choice },
    });
  }

  async function patchGlobalSettings(patch: PersonalPatch): Promise<WorkspaceSettings> {
    await savePreferences(patch);
    return globalSettings.value;
  }
  async function setSearchEnabled(enabled: boolean): Promise<WorkspaceSettings> {
    return patchGlobalSettings({ search_enabled: enabled });
  }

  async function setResponseVerbosity(verbosity: ResponseVerbosity): Promise<WorkspaceSettings> {
    return patchGlobalSettings({ response_verbosity: verbosity });
  }

  async function resetGlobalSettingsToDefault(): Promise<WorkspaceSettings> {
    const resettable = catalog.value.filter(
      (h) => h.default_model && modelsFor(h.harness_id).some((m) => m.id === h.default_model),
    );
    await savePreferences({
      harness_preferences: Object.fromEntries(
        resettable.map((h) => [h.harness_id, { default: null }]),
      ),
      title_config: null,
      search_enabled: true,
      approval_mode: 'auto',
      response_verbosity: 'default',
    });
    return globalSettings.value;
  }

  let refreshRevision = 0;
  async function refreshCapabilities(firstUse = false) {
    const revision = ++refreshRevision;
    const api = getApiClient(pinia);
    const epoch = lifetime;
    valid(epoch);
    const res = await api.getAccountCapabilities(firstUse);
    valid(epoch);
    if (revision === refreshRevision) {
      setCapabilities(res);
    }
    return res;
  }

  async function prepareModel(id: string, model: string) {
    const epoch = lifetime;
    valid(epoch);
    // Check a selection without handing over the draft. Refresh even on rejection
    // so a removed selection cannot remain available after a missed WS event.
    try {
      await getApiClient(pinia).queryModels(id, { ids: [model], prepare: true });
    } finally {
      valid(epoch);
      await refreshCapabilities();
      valid(epoch);
      await resolveModels(id, model);
    }
    valid(epoch);
  }

  async function recheckConnection(id?: string, model?: string | null) {
    // A capabilities read intentionally reuses a failed discovery. Only an
    // existing visible selection can request a retry of its own connection.
    if (id && model) {
      const state = modelsFor(id).find((m) => m.id === model)?.catalog_state;
      if (state === 'stale' || state === 'failed') {
        await prepareModel(id, model);
        return;
      }
    }
    await refreshCapabilities();
    await resolveModels(id, model);
  }

  let backupRead = 0;
  async function loadBackups(active?: () => boolean): Promise<BackupRecord[]> {
    const request = ++backupRead;
    isLoadingBackups.value = true;
    try {
      const epoch = lifetime;
      valid(epoch);
      const current = () => request === backupRead && epoch === lifetime && device.live();
      const list = await recoverRead(
        () => getApiClient(pinia).listBackups(),
        () => current() && !!active?.(),
      );
      valid(epoch);
      if (current() && (!active || active())) backups.value = list;
      return list;
    } finally {
      if (request === backupRead) isLoadingBackups.value = false;
    }
  }

  async function createBackup(): Promise<BackupRecord> {
    isCreatingBackup.value = true;
    try {
      const epoch = lifetime;
      valid(epoch);
      const created = await getApiClient(pinia).createBackup();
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
      await getApiClient(pinia).restoreBackup(backupId, { confirm: true });
      valid(epoch);
      return reloadLibrary(pinia);
    } finally {
      isRestoringBackup.value = false;
    }
  }

  function resetBackendCache(): void {
    lifetime++;
    refreshingChoices = 0;
    initVersion++;
    refreshRevision++;
    saves = 0;
    savingSince.value = undefined;
    isLoadingBackups.value = isCreatingBackup.value = isRestoringBackup.value = false;
    if (mediaQueryList && mediaListener)
      mediaQueryList.removeEventListener('change', mediaListener);
    mediaQueryList = mediaListener = null;
    localPrefs.value = { ...DEFAULT_LOCAL_PREFS };
    if (!endpoint && typeof document !== 'undefined') {
      const root = document.documentElement;
      root.classList.remove('dark');
      root.removeAttribute('data-accent');
      root.removeAttribute('data-markdown-theme');
      for (const key of [...ACCENT_CSS_VARS, '--reading-font-size', '--reading-max-width'])
        root.style.removeProperty(key);
    }
    requests.clear();
    accountCapabilities.value = null;
    accountSettings.value = null;
    window.clearTimeout(speechTimer);
    speechGeneration++;
    speechBusy = false;
    speechModel.value = undefined;
    preferenceConflict.value = undefined;
    isInitialized.value = false;
    backups.value = [];
  }

  return {
    localPrefs,
    preferSteer,
    reloadPreferences,
    accountCapabilities,
    accountSettings,
    registered,
    refreshSettings,
    refreshAfterQuestion,
    savePreferences,
    preferenceConflict,
    retryPreferences,
    confirmChoice,
    resolvedTheme,
    activeAccentLabel,
    globalSettings,
    backups,
    isInitialized,
    isSavingSettings,
    savingSince,
    isLoadingBackups,
    isCreatingBackup,
    isRestoringBackup,
    configuredHarnessIds,
    availableHarnessIds,
    askableFor,
    askableHarnessIds,
    development,
    sessionHarness,
    rememberChoice,
    newSessionHarnessId,
    newSessionCombo,
    refreshCapabilities,
    syncNative,
    harness,
    defaultsFor,
    modelsFor,
    queryModels,
    resolveModels,
    requestSidebarModel,
    requireQuestionSelection,
    filesCapability,
    needsFirstUseConfirmation,
    applyLocalPrefsToDom,
    setTheme,
    setAccentColor,
    setCustomAccentColor,
    setMarkdownTheme,
    setFontSize,
    setChatWidth,
    setSendShortcut,
    setDefaultSteer,
    localSpeech,
    voiceEnabled,
    speechModel,
    updateSpeechModel,
    setWorkspaceViewMode,
    toggleWorkspaceViewMode,
    setMaterialsDrawerOpen,
    toggleMaterialsDrawer,
    resetLocalPreferences,
    init,
    patchGlobalSettings,
    setSearchEnabled,
    setResponseVerbosity,
    resetGlobalSettingsToDefault,
    recheckConnection,
    loadBackups,
    createBackup,
    restoreBackup,
    resetBackendCache,
  };
});
