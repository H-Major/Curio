<script setup lang="ts">
import { useWaitPhase } from '@/composables/useWaitPhase';
import {
  harnessSectionKey,
  type HarnessSectionName,
} from '@/composables/useConnectionSettings';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { computed, defineAsyncComponent, nextTick, provide, ref, watch } from 'vue';
import {
  ArchiveRestore,
  CircleUserRound,
  Users,
  ListChecks,
  Check,
  ChevronDown,
  Copy,
  Cpu,
  Database,
  Globe,
  Keyboard,
  Monitor,
  Moon,
  Palette,
  Pipette,
  Plug,
  PlugZap,
  RotateCcw,
  ShieldCheck,
  Sun,
  Wifi,
} from 'lucide-vue-next';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { useAuthStore } from '@/stores/auth';
import { useReauth } from '@/composables/useReauth';
import type { SettingsTarget } from '@/composables/useSettingsNavigation';
import { authFailure } from '@/lib/authForms';
import AccountHarnessPanel from '@/components/settings/AccountHarnessPanel.vue';
import LegacyPreferences from '@/components/settings/LegacyPreferences.vue';
import PreferenceConflict from '@/components/settings/PreferenceConflict.vue';
import MyAccount from '@/components/settings/MyAccount.vue';
import SettingsLayout from '@/components/settings/SettingsLayout.vue';
import SettingRow from '@/components/settings/SettingRow.vue';
import Input from '@/components/ui/Input.vue';
import Separator from '@/components/ui/Separator.vue';
import Slider from '@/components/ui/Slider.vue';
import Switch from '@/components/ui/Switch.vue';
import BranchSummarySettings from './BranchSummarySettings.vue';
import AuxiliaryModelSettings from './AuxiliaryModelSettings.vue';
import HarnessDefaults from './HarnessDefaults.vue';
import HarnessIcon from './HarnessIcon.vue';
import CodexConnectionSettings from './CodexConnectionSettings.vue';
import CodexModelSettings from './CodexModelSettings.vue';
import ConfirmDialog from './ConfirmDialog.vue';
import { pushToast } from '@/lib/toast';
import { formatDateTime } from '@/lib/utils';
import { useProjectStore, useSettingsStore } from '@/stores';
import {
  ACCENT_PRESETS,
  CHAT_WIDTH_MAX,
  CHAT_WIDTH_MIN,
  CHAT_WIDTH_PRESETS,
  DEFAULT_LOCAL_PREFS,
  FONT_SIZE_MAX,
  FONT_SIZE_MIN,
  FONT_SIZE_PRESETS,
  MARKDOWN_THEMES,
  RESPONSE_VERBOSITY_OPTIONS,
  type ResponseVerbosity,
  type ThemeMode,
} from '@/stores/settings';
import type { BackupRecord } from '@/types/api';

const props = defineProps<{
  open: boolean;
  startArchived?: boolean;
  connectionTarget?: SettingsTarget;
}>();

const emit = defineEmits<{
  'update:open': [value: boolean];
  'restored-backup': [];
}>();

const auth = useAuthStore();
const viewer = computed(() => auth.view?.state === 'authenticated' ? auth.view : undefined);
const device = useDevicePreferences();
const legacy = computed(() => device.legacy && !auth.view);
const admin = computed(() => viewer.value?.user.role === 'admin');
const localAdmin = computed(() => admin.value && viewer.value?.entry === 'local' && viewer.value.permissions.includes('host.manage'));
const reauth = useReauth();
const UserManagement = defineAsyncComponent(() => import('@/components/settings/UserManagement.vue'));
const PolicyPanel = defineAsyncComponent(() => import('@/components/settings/PolicyPanel.vue'));
const AuditPanel = defineAsyncComponent(() => import('@/components/settings/AuditPanel.vue'));
const PublicAccess = defineAsyncComponent(() => import('@/components/settings/PublicAccess.vue'));

const allItems = [
  { id: 'account', label: '我的账号', icon: CircleUserRound },
  { id: 'users', label: '用户管理', icon: Users },
  { id: 'appearance', label: '外观与阅读', icon: Palette },
  { id: 'input', label: '输入', icon: Keyboard },
  { id: 'model', label: '模型与搜索', icon: Cpu },
  { id: 'harness', label: 'Harness 设置', icon: PlugZap },
  { id: 'security', label: '安全', icon: ShieldCheck },
  { id: 'audit', label: '安全审计', icon: ListChecks },
  { id: 'public', label: '公网访问', icon: Globe },
  { id: 'network', label: '局域网访问', icon: Wifi },
  { id: 'domains', label: '公网域名', icon: Globe },
  { id: 'archive', label: '已归档内容', icon: ArchiveRestore },
  { id: 'data', label: '数据备份与恢复', icon: Database },
] as const;

type NavId = (typeof allItems)[number]['id'];
function visible(id: NavId) {
  const can = viewer.value?.permissions;
  switch (id) {
    case 'account': return !!viewer.value;
    case 'users': return admin.value && can?.includes('users.manage') && can.includes('policy.manage');
    case 'security': return legacy.value || (admin.value && can?.includes('policy.manage'));
    case 'audit': return admin.value && can?.includes('audit.read');
    case 'public': return localAdmin.value;
    case 'network': case 'domains': return legacy.value;
    case 'harness': return harnessTabs.value.length > 0;
    default: return true;
  }
}
const navItems = computed(() => allItems.filter(({ id }) => visible(id)));
const OpenCodeSettings = defineAsyncComponent(() => import('./opencode/OpenCodeSettings.vue'));
const PublicDomainSettings = defineAsyncComponent(() => import('./PublicDomainSettings.vue'));
const SecuritySettings = defineAsyncComponent(() => import('./SecuritySettings.vue'));
const DshSettings = defineAsyncComponent(() => import('./dsh/DshSettings.vue'));
const AntigravitySettings = defineAsyncComponent(() => import('./antigravity/AntigravitySettings.vue'));
const harnessExpanded = ref(true);
const sectionTarget = ref<HarnessSectionName>();
provide(harnessSectionKey, sectionTarget);
const codexConnection = ref<InstanceType<typeof CodexConnectionSettings>>();
const builtInTabs = [
  { id: 'codex', label: 'Codex' },
  { id: 'opencode', label: 'OpenCode' },
  { id: 'antigravity', label: 'Antigravity' },
  { id: 'dsh', label: 'DeepSeek Harness' },
] as const;
const harnessTabs = computed(() => legacy.value ? [
  ...builtInTabs,
  ...settingsStore.configuredHarnessIds
    .filter((id) => id !== settingsStore.activeHarnessId && !builtInTabs.some((tab) => tab.id === id))
    .map((id) => ({
      id: `provider-${id}` as const,
      label: id,
      harnessId: id,
    })),
] : (settingsStore.accountCapabilities?.harnesses ?? []).map(h => ({
  id: `provider-${h.harness_id}` as const,
  harnessId: h.harness_id,
  label: h.display_name,
  icon: h.icon_key,
})));
type SettingsTab = Exclude<NavId, 'harness'> | (typeof harnessTabs.value)[number]['id'];

const settingsStore = useSettingsStore();
const savePhase = useWaitPhase(() => settingsStore.savingSince);
const activeTab = ref<SettingsTab>('appearance');
const directory = useProjectStore();
const actions = useCatalogActions();
watch(
  () => props.open && activeTab.value === 'archive',
  (open) => {
    directory.archiveOpen = open;
    if (open) void directory.refreshArchive();
  },
);
const activeHarnessTab = computed(() =>
  harnessTabs.value.find((tab) => tab.id === activeTab.value),
);
const currentNav = computed(() =>
  activeHarnessTab.value && !harnessExpanded.value ? 'harness' : activeTab.value,
);
const navigation = ref<HTMLElement>();
const pageTitle = computed(
  () => activeHarnessTab.value?.label ?? navItems.value.find((item) => item.id === activeTab.value)?.label,
);
const selectedHarness = computed(() => {
  const tab = activeHarnessTab.value;
  return tab && ('harnessId' in tab ? tab.harnessId : tab.id);
});
watch(pageTitle, (title) => {
  if (!title && props.open) activeTab.value = 'appearance';
});
const jump = ref<'security' | 'users'>();
function goPolicy(id: 'security' | 'users') {
  if (!visible(id)) return;
  jump.value = id;
  activeTab.value = id;
}
function revealNav(selector = '[aria-current="page"]') {
  const nav = navigation.value;
  const target = nav?.querySelector<HTMLElement>(selector);
  if (!nav || !target) return;
  target.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
}
watch(currentNav, () => revealNav(), { flush: 'post' });
// 重开设置或桌面切换到窄屏抽屉时，当前子项也应可见。
watch(navigation, (nav, _, cleanup) => {
  if (!nav || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(() => revealNav());
  observer.observe(nav);
  cleanup(() => observer.disconnect());
});

function chooseCategory(id: NavId | SettingsTab, select: () => void) {
  if (id === 'harness') {
    harnessExpanded.value = !harnessExpanded.value;
    if (harnessExpanded.value && !activeHarnessTab.value) {
      void nextTick(() => revealNav('#harness-settings-tabs'));
    }
    return;
  }
  sectionTarget.value = undefined;
  activeTab.value = id;
  jump.value = undefined;
  select();
}

function openHarness(id: (typeof harnessTabs.value)[number]['id']) {
  harnessExpanded.value = true;
  activeTab.value = id;
  jump.value = undefined;
  const descriptor = selectedHarness.value && settingsStore.registered.get(selectedHarness.value);
  sectionTarget.value = (legacy.value && id === 'codex') ||
    (descriptor && descriptor.features.connections === 'single') ||
    settingsStore.harness(selectedHarness.value)?.models.length
    ? 'models'
    : 'connection';
}

const tabClass = (selected: boolean) => [
  'flex items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-left text-sm w-full transition-colors [overflow-wrap:anywhere]',
  selected
    ? 'bg-[var(--accent-primary-soft)] text-[var(--text-primary)] font-medium'
    : 'text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]',
];

const customAccentHexInput = ref(settingsStore.localPrefs.customAccentColor);
const choosingRestore = ref(false);
const restoreCandidate = ref<BackupRecord | null>(null);

// 旧单库迁入个人工作区后也会成为 bundle_v2，格式本身不能说明是否含附件。
function backupLabel(item: BackupRecord) {
  if (item.format === 'sqlite_v1') return '旧版单库（无附件）';
  if ((item.missing_count ?? 0) > 0) return '整套备份（附件缺失）';
  if (item.attachment_count == null) return '整套备份';
  return item.attachment_count > 0 ? '整套备份（含附件）' : '整套备份（无附件）';
}

const restoreDetail = computed(() => {
  const item = restoreCandidate.value;
  if (!item) return '';
  const single = item.format === 'sqlite_v1';
  const count = single ? 0 : item.attachment_count;
  const missing = item.missing_count ?? 0;
  const attachments = count == null ? '附件数量未知' : `${count} 份附件`;
  const warning = count != null && count <= missing ? '恢复后将清空现有附件。' : '';
  const summary = [
    `${item.tree_count} 棵树`,
    `${item.branch_count} 个分支`,
    attachments + (missing > 0 ? `（缺失 ${missing} 份）` : ''),
    formatBytes(item.size_bytes),
  ].join(' · ');
  return (
    (single ? '该备份为旧版无附件单库格式。' : '') +
    warning +
    `备份于 ${formatDateTime(item.created_at)}，${summary}。` +
    '恢复成功后将清空本地缓存、关闭已打开预览、重建实时连接并重新加载对话树与草稿。'
  );
});

const themeOptions: Array<{ value: ThemeMode; label: string }> = [
  { value: 'dark', label: '深色' },
  { value: 'light', label: '浅色' },
  { value: 'system', label: '跟随系统' },
];

watch(
  [() => props.open, () => props.startArchived, () => props.connectionTarget],
  ([isOpen]) => {
    jump.value = undefined;
    if (isOpen) {
      harnessExpanded.value = true;
      sectionTarget.value = undefined;
      if (props.startArchived) activeTab.value = 'archive';
      else if (props.connectionTarget) {
        const target = props.connectionTarget;
        const selected = typeof target === 'string' ? target :
          harnessTabs.value.find(tab => ('harnessId' in tab ? tab.harnessId : tab.id) === target.harness)?.id;
        activeTab.value = selected && (navItems.value.some(item => item.id === selected) ||
          harnessTabs.value.some(item => item.id === selected)) ? selected : 'appearance';
        if (viewer.value && activeHarnessTab.value) sectionTarget.value = 'connection';
      }
      else if (!pageTitle.value) activeTab.value = 'appearance';
      customAccentHexInput.value = settingsStore.localPrefs.customAccentColor;
    } else {
      sectionTarget.value = undefined;
      restoreCandidate.value = null;
    }
  },
  { immediate: true },
);

// 等待本机会话就绪，进入备份分组时再读列表。
watch(
  () => props.open && activeTab.value === 'data' && settingsStore.isInitialized && !!(viewer.value || legacy.value),
  (visible) => {
    if (visible) void settingsStore.loadBackups().catch((err) => {
      pushToast(err instanceof Error ? err.message : '读取备份列表失败', { variant: 'danger' });
    });
  },
);

watch(
  () => settingsStore.localPrefs.customAccentColor,
  (hex) => {
    if (customAccentHexInput.value.trim().toUpperCase() !== hex) {
      customAccentHexInput.value = hex;
    }
  },
);

function handleColorPickerInput(event: Event) {
  const value = (event.target as HTMLInputElement).value;
  const upper = value.toUpperCase();
  customAccentHexInput.value = upper;
  settingsStore.setCustomAccentColor(upper);
}

function handleCustomHexInput(value: string) {
  customAccentHexInput.value = value;
  const trimmed = value.trim();
  if (/^#?[0-9a-fA-F]{6}$/.test(trimmed)) {
    settingsStore.setCustomAccentColor(trimmed);
  }
}

function handleCustomHexCommit() {
  settingsStore.setCustomAccentColor(customAccentHexInput.value);
  customAccentHexInput.value = settingsStore.localPrefs.customAccentColor;
}

const isLocalClient = computed(() => {
  if (typeof window === 'undefined') return true;
  return ['127.0.0.1', 'localhost'].includes(window.location.hostname);
});

const lanUrls = computed(() => settingsStore.capabilities?.lan_urls ?? []);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

async function handleToggleSearch(enabled: boolean) {
  try {
    await settingsStore.setSearchEnabled(enabled);
    pushToast(enabled ? '已开启按需联网搜索' : '已关闭联网搜索', { variant: 'info' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '更新搜索开关失败', { variant: 'danger' });
  }
}

async function handleSelectVerbosity(verbosity: ResponseVerbosity) {
  try {
    await settingsStore.setResponseVerbosity(verbosity);
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '更新回答详略度失败', { variant: 'danger' });
  }
}

async function handleToggleLanAccess(enabled: boolean) {
  try {
    await settingsStore.setLanAccessEnabled(enabled);
    pushToast(enabled ? '已开放局域网访问' : '已关闭局域网访问', { variant: 'info' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '更新局域网访问开关失败', { variant: 'danger' });
  }
}

async function handleCopyLanUrl(url: string) {
  try {
    await navigator.clipboard.writeText(url);
    pushToast('已复制局域网访问地址', { variant: 'success' });
  } catch {
    pushToast('复制失败，请手动复制地址', { variant: 'warning' });
  }
}

async function handleResetModelSettings() {
  try {
    await settingsStore.resetGlobalSettingsToDefault();
    pushToast('已恢复模型与搜索默认配置', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '恢复默认配置失败', { variant: 'danger' });
  }
}

function handleResetLocalPrefs() {
  settingsStore.resetLocalPreferences();
  pushToast('已恢复外观、主题色、字号、宽度与输入默认偏好', { variant: 'success' });
}

async function handleCreateBackup() {
  try {
    await settingsStore.createBackup();
    pushToast(viewer.value ? '已创建我的工作区备份' : '已创建全部应用数据的本地备份', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '创建备份失败', { variant: 'danger' });
  }
}

async function chooseRestore(item: BackupRecord, force = false) {
  if (choosingRestore.value || settingsStore.isRestoringBackup) return;
  choosingRestore.value = true;
  const session = viewer.value?.session.id;
  try {
    if (!legacy.value && (!session || !(await reauth('恢复我的备份', formatDateTime(item.created_at), force)))) return;
    if (session === viewer.value?.session.id && props.open && activeTab.value === 'data') restoreCandidate.value = item;
  } finally {
    choosingRestore.value = false;
  }
}

async function handleConfirmRestore() {
  if (!restoreCandidate.value || settingsStore.isRestoringBackup) return;
  const item = restoreCandidate.value;
  try {
    await settingsStore.restoreBackup(restoreCandidate.value.id);
    restoreCandidate.value = null;
    // The authenticated store already invalidates the old library and reloads.
    if (legacy.value) emit('restored-backup');
  } catch (err) {
    restoreCandidate.value = null;
    if (viewer.value && authFailure(err).reauth) {
      await nextTick();
      await chooseRestore(item, true);
      return;
    }
    pushToast(err instanceof Error ? err.message : '恢复备份失败', { variant: 'danger' });
  }
}
</script>

<template>
  <SettingsLayout
    v-if="open && (viewer || legacy)"
    :page="activeTab"
    :title="pageTitle"
    @back="emit('update:open', false)"
    @reveal="revealNav()"
  >
    <template #navigation="{ select }">
      <!-- 左侧分组导航 -->
      <nav
        ref="navigation"
        aria-label="设置分组"
        class="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto overscroll-contain"
      >
        <div v-for="item in navItems" :key="item.id" class="shrink-0">
          <button
            type="button"
            :class="tabClass(currentNav === item.id)"
            :aria-expanded="item.id === 'harness' ? harnessExpanded : undefined"
            :aria-current="currentNav === item.id ? 'page' : undefined"
            :aria-controls="item.id === 'harness' ? 'harness-settings-tabs' : undefined"
            @click="chooseCategory(item.id, select)"
          >
            <component :is="item.icon" :size="17" :stroke-width="1.75" />
            {{ item.label }}
            <ChevronDown
              v-if="item.id === 'harness'"
              :size="13"
              class="ml-auto shrink-0 transition-transform"
              :class="{ 'rotate-180': harnessExpanded }"
            />
          </button>
          <div
            v-if="item.id === 'harness'"
            v-show="harnessExpanded"
            id="harness-settings-tabs"
            class="ml-5 mt-0.5 flex flex-col gap-0.5"
          >
            <button
              v-for="tab in harnessTabs"
              :key="tab.id"
              type="button"
              :aria-current="currentNav === tab.id ? 'page' : undefined"
              :class="tabClass(currentNav === tab.id)"
              @click="chooseCategory(tab.id, select)"
            >
              <HarnessIcon v-if="'icon' in tab" :harness="String(tab.icon)" :size="17" />
              <Plug
                v-else-if="'harnessId' in tab"
                :size="17"
                :stroke-width="1.75"
                class="shrink-0"
                aria-hidden="true"
              />
              <HarnessIcon v-else :harness="tab.id" :size="17" />
              {{ tab.label }}
            </button>
          </div>
        </div>
      </nav>
    </template>
    <template #default>
        <div
          v-if="savePhase === 'slow' || savePhase === 'long'"
          class="pointer-events-none sticky top-0 z-10 h-0"
          role="status"
        >
          <span class="ml-auto block w-fit rounded-full bg-[var(--bg-subtle)] px-3 py-1 text-xs text-[var(--text-secondary)]">
            保存中…
          </span>
        </div>
        <PreferenceConflict v-if="viewer && settingsStore.preferenceConflict" />
        <MyAccount v-if="viewer && activeTab === 'account'" :view="viewer" />
        <UserManagement v-if="activeTab === 'users' && visible('users')" :focus-policy="jump==='users'" @security="goPolicy('security')" />
        <PolicyPanel v-if="viewer && activeTab === 'security' && visible('security')" :local-admin="localAdmin" :focus-policy="jump==='security'" @users="goPolicy('users')" />
        <AuditPanel v-if="activeTab === 'audit' && visible('audit')" />
        <PublicAccess v-if="activeTab === 'public' && localAdmin" />
        <!-- 1. 外观与阅读 -->
        <section v-if="activeTab === 'appearance'">
          <SettingRow label="主题模式">
            <div class="flex flex-wrap gap-2">
              <button
                v-for="opt in themeOptions"
                :key="opt.value"
                type="button"
                :data-testid="`theme-mode-${opt.value}`"
                class="flex items-center justify-center gap-1.5 rounded-[var(--radius-md)] border px-3 py-2 text-xs font-medium transition-colors"
                :class="
                  settingsStore.localPrefs.theme === opt.value
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
                    : 'border-[var(--border-default)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]'
                "
                @click="settingsStore.setTheme(opt.value)"
              >
                <Sun v-if="opt.value === 'light'" :size="14" :stroke-width="1.75" />
                <Moon v-else-if="opt.value === 'dark'" :size="14" :stroke-width="1.75" />
                <Monitor v-else :size="14" :stroke-width="1.75" />
                {{ opt.label }}
              </button>
            </div>
          </SettingRow>

          <Separator />

          <!-- 主题色（纯颜色点预设 + 自定义色值） -->
          <SettingRow label="主题色">
            <div class="flex flex-wrap items-center gap-2.5">
              <button
                v-for="preset in ACCENT_PRESETS"
                :key="preset.id"
                type="button"
                :data-testid="`accent-preset-${preset.id}`"
                :data-accent-swatch="preset.id"
                :title="preset.label"
                :aria-label="preset.label"
                :aria-pressed="settingsStore.localPrefs.accentColor === preset.id"
                class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] ring-1 ring-inset ring-black/15 transition-transform focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--bg-surface)]"
                :class="
                  settingsStore.localPrefs.accentColor === preset.id
                    ? 'scale-105 ring-2 ring-[var(--text-primary)] ring-offset-2 ring-offset-[var(--bg-surface)]'
                    : 'hover:scale-105'
                "
                @click="settingsStore.setAccentColor(preset.id)"
              >
                <Check
                  v-if="settingsStore.localPrefs.accentColor === preset.id"
                  :size="13"
                  :stroke-width="2.5"
                />
              </button>

              <span class="mx-0.5 h-5 w-px bg-[var(--border-default)]" aria-hidden="true" />

              <label
                title="自定义主题色"
                class="relative inline-flex h-7 w-7 cursor-pointer items-center justify-center overflow-hidden rounded-full ring-1 ring-inset ring-black/15 transition-transform hover:scale-105 focus-within:ring-2 focus-within:ring-[var(--accent-primary)] focus-within:ring-offset-2 focus-within:ring-offset-[var(--bg-surface)]"
                :class="
                  settingsStore.localPrefs.accentColor === 'custom'
                    ? 'scale-105 ring-2 ring-[var(--text-primary)] ring-offset-2 ring-offset-[var(--bg-surface)]'
                    : ''
                "
                :style="{ backgroundColor: settingsStore.localPrefs.customAccentColor }"
              >
                <Pipette
                  :size="12"
                  :stroke-width="2"
                  class="text-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.55)]"
                />
                <input
                  type="color"
                  aria-label="选择自定义主题色"
                  data-testid="custom-accent-picker"
                  :value="settingsStore.localPrefs.customAccentColor"
                  class="absolute inset-0 h-full w-full cursor-pointer opacity-0"
                  @input="handleColorPickerInput"
                />
              </label>

              <Input
                type="text"
                class="h-7 w-24 font-mono text-xs uppercase"
                aria-label="自定义主题色十六进制色值"
                data-testid="custom-accent-hex"
                placeholder="十六进制色值"
                :model-value="customAccentHexInput"
                @update:model-value="handleCustomHexInput"
                @blur="handleCustomHexCommit"
                @keydown.enter.prevent="handleCustomHexCommit"
              />
            </div>
          </SettingRow>

          <Separator />

          <!-- Markdown 显示主题 -->
          <SettingRow label="Markdown 主题" wide>
            <template #value>
              <span
                class="text-xs font-medium text-[var(--accent-primary)]"
                data-testid="active-markdown-theme-label"
              >
                {{ settingsStore.activeMarkdownThemeLabel }}
              </span>
            </template>
            <div class="grid grid-cols-[repeat(auto-fit,minmax(min(172px,100%),1fr))] gap-2">
              <button
                v-for="mdTheme in MARKDOWN_THEMES"
                :key="mdTheme.id"
                type="button"
                :data-testid="`markdown-theme-${mdTheme.id}`"
                :aria-pressed="settingsStore.localPrefs.markdownTheme === mdTheme.id"
                class="flex flex-col items-start gap-2 rounded-[var(--radius-md)] border px-3 py-2.5 text-left transition-colors"
                :class="
                  settingsStore.localPrefs.markdownTheme === mdTheme.id
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--text-primary)]'
                    : 'border-[var(--border-default)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
                "
                @click="settingsStore.setMarkdownTheme(mdTheme.id)"
              >
                <div class="flex w-full items-center justify-between gap-2">
                  <span class="text-xs font-semibold text-[var(--text-primary)]">
                    {{ mdTheme.label }}
                  </span>
                  <Check
                    v-if="settingsStore.localPrefs.markdownTheme === mdTheme.id"
                    :size="13"
                    :stroke-width="2"
                    class="shrink-0 text-[var(--accent-primary)]"
                  />
                </div>
                <div
                  :data-markdown-theme-swatch="mdTheme.id"
                  :data-testid="`markdown-theme-palette-${mdTheme.id}`"
                  class="flex flex-wrap items-center gap-1 @[400px]:gap-1.5"
                  aria-hidden="true"
                >
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-heading-1)] ring-1 ring-inset ring-black/15"
                    title="一级标题"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-heading-2)] ring-1 ring-inset ring-black/15"
                    title="二级标题"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-heading-3)] ring-1 ring-inset ring-black/15"
                    title="三级标题"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-strong)] ring-1 ring-inset ring-black/15"
                    title="加粗强调"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-inline-code-text)] ring-1 ring-inset ring-black/15"
                    title="行内代码"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-blockquote-border)] ring-1 ring-inset ring-black/15"
                    title="引用块"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-marker)] ring-1 ring-inset ring-black/15"
                    title="列表标记"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-link)] ring-1 ring-inset ring-black/15"
                    title="链接"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-code-bg)] ring-1 ring-inset ring-[var(--md-code-border)]"
                    title="代码块底色"
                  />
                </div>
              </button>
            </div>
          </SettingRow>

          <Separator />

          <!-- 阅读字号（3 档预设 + 12~22px 自定义） -->
          <SettingRow label="阅读字号" wide>
            <template #value>
              <span class="text-xs font-medium text-[var(--accent-primary)]">
                {{ settingsStore.localPrefs.fontSize }}px
              </span>
            </template>
            <div class="flex flex-wrap items-center @[580px]:justify-end gap-2">
              <Button
                v-for="preset in FONT_SIZE_PRESETS"
                :key="preset.value"
                :variant="settingsStore.localPrefs.fontSize === preset.value ? 'subtle' : 'outline'"
                size="xs"
                @click="settingsStore.setFontSize(preset.value)"
              >
                {{ preset.label }} {{ preset.value }}px
              </Button>
            </div>
            <div class="flex items-center gap-3">
              <Slider
                :model-value="settingsStore.localPrefs.fontSize"
                :min="FONT_SIZE_MIN"
                :max="FONT_SIZE_MAX"
                :step="1"
                aria-label="自定义阅读字号"
                @update:model-value="settingsStore.setFontSize($event)"
              />
              <Input
                type="number"
                aria-label="阅读字号数值"
                class="h-8 w-20 text-xs"
                :min="FONT_SIZE_MIN"
                :max="FONT_SIZE_MAX"
                :model-value="settingsStore.localPrefs.fontSize"
                @update:model-value="settingsStore.setFontSize(Number($event) || DEFAULT_LOCAL_PREFS.fontSize)"
              />
            </div>
          </SettingRow>

          <Separator />

          <!-- 对话区宽度（3 档预设 + 560~1200px 自定义） -->
          <SettingRow label="对话区宽度" wide>
            <template #value>
              <span class="text-xs font-medium text-[var(--accent-primary)]">
                {{ settingsStore.localPrefs.chatWidth }}px
              </span>
            </template>
            <div class="flex flex-wrap items-center @[580px]:justify-end gap-2">
              <Button
                v-for="preset in CHAT_WIDTH_PRESETS"
                :key="preset.value"
                :variant="settingsStore.localPrefs.chatWidth === preset.value ? 'subtle' : 'outline'"
                size="xs"
                @click="settingsStore.setChatWidth(preset.value)"
              >
                {{ preset.label }} {{ preset.value }}px
              </Button>
            </div>
            <div class="flex items-center gap-3">
              <Slider
                :model-value="settingsStore.localPrefs.chatWidth"
                :min="CHAT_WIDTH_MIN"
                :max="CHAT_WIDTH_MAX"
                :step="10"
                aria-label="自定义对话区宽度"
                @update:model-value="settingsStore.setChatWidth($event)"
              />
              <Input
                type="number"
                aria-label="对话区宽度数值"
                class="h-8 w-24 text-xs"
                :min="CHAT_WIDTH_MIN"
                :max="CHAT_WIDTH_MAX"
                :step="10"
                :model-value="settingsStore.localPrefs.chatWidth"
                @update:model-value="settingsStore.setChatWidth(Number($event) || DEFAULT_LOCAL_PREFS.chatWidth)"
              />
            </div>
          </SettingRow>

          <Separator />

          <div class="flex items-center justify-between gap-3 pt-4">
            <p class="text-xs text-[var(--text-secondary)]">
              恢复外观、主题色、Markdown 主题、阅读字号、对话宽度与快捷键为默认值（不影响应用数据）。
            </p>
            <Button variant="outline" size="xs" @click="handleResetLocalPrefs">
              <RotateCcw :size="13" :stroke-width="1.75" />
              恢复偏好默认
            </Button>
          </div>
          <LegacyPreferences v-if="admin" />
        </section>

        <!-- 2. 输入设置 -->
        <section v-else-if="activeTab === 'input'" class="space-y-4">
          <SettingRow label="发送快捷键" wide>
            <div class="space-y-2">
              <label
                class="flex cursor-pointer items-start gap-3 rounded-[var(--radius-md)] border p-3 transition-colors"
                :class="
                  settingsStore.localPrefs.sendShortcut === 'enter'
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]/50'
                    : 'border-[var(--border-default)] hover:bg-[var(--bg-subtle)]/50'
                "
              >
                <input
                  type="radio"
                  name="send-shortcut"
                  :checked="settingsStore.localPrefs.sendShortcut === 'enter'"
                  class="mt-0.5 accent-[var(--accent-primary)]"
                  @change="settingsStore.setSendShortcut('enter')"
                />
                <div class="text-xs">
                  <p class="font-medium text-[var(--text-primary)]">Enter 发送，Shift + Enter 换行</p>
                  <p class="mt-0.5 text-[var(--text-secondary)]">适合高频快速追问与短问题输入。</p>
                </div>
              </label>

              <label
                class="flex cursor-pointer items-start gap-3 rounded-[var(--radius-md)] border p-3 transition-colors"
                :class="
                  settingsStore.localPrefs.sendShortcut === 'ctrl_enter'
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]/50'
                    : 'border-[var(--border-default)] hover:bg-[var(--bg-subtle)]/50'
                "
              >
                <input
                  type="radio"
                  name="send-shortcut"
                  :checked="settingsStore.localPrefs.sendShortcut === 'ctrl_enter'"
                  class="mt-0.5 accent-[var(--accent-primary)]"
                  @change="settingsStore.setSendShortcut('ctrl_enter')"
                />
                <div class="text-xs">
                  <p class="font-medium text-[var(--text-primary)]">Ctrl / Cmd + Enter 发送，Enter 换行</p>
                  <p class="mt-0.5 text-[var(--text-secondary)]">适合编写多段落、带代码片段的长问题。</p>
                </div>
              </label>
            </div>
          </SettingRow>
        </section>

        <!-- 3. 模型与搜索 -->
        <section v-else-if="activeTab === 'model'" class="space-y-4">
          <div v-if="viewer" class="flex flex-wrap gap-3">
            <button v-for="tab in harnessTabs" :key="tab.id" type="button" class="text-left text-xs text-[var(--accent-primary)] hover:underline" @click="openHarness(tab.id)">前往 {{ tab.label }} 设置</button>
          </div>
          <template v-else-if="legacy">
          <button
            type="button"
            class="text-left text-xs text-[var(--accent-primary)] hover:underline"
            @click="openHarness('codex')"
          >
            前往 Codex 设置，管理展示的模型和默认组合
          </button>
          <button
            type="button"
            class="block text-left text-xs text-[var(--accent-primary)] hover:underline"
            @click="openHarness('opencode')"
          >
            前往 OpenCode 设置，管理连接、提供商和模型
          </button>
          <button
            type="button"
            class="block text-left text-xs text-[var(--accent-primary)] hover:underline"
            @click="openHarness('antigravity')"
          >
            前往 Antigravity 设置，管理连接和模型
          </button>
          <button type="button" class="block text-left text-xs text-[var(--accent-primary)] hover:underline" @click="openHarness('dsh')">
            前往 DeepSeek Harness 设置，管理连接和模型
          </button>
          </template>
          <AuxiliaryModelSettings />
          <BranchSummarySettings />
          <Separator />

          <SettingRow label="回答详略度" wide>
            <template #value>
              <span
                class="text-xs font-medium text-[var(--accent-primary)]"
                data-testid="active-verbosity-label"
              >
                {{
                  RESPONSE_VERBOSITY_OPTIONS.find(
                    (opt) => opt.value === settingsStore.globalSettings.response_verbosity,
                  )?.label ?? '均衡'
                }}
              </span>
            </template>
            <div class="grid grid-cols-[repeat(auto-fit,minmax(min(120px,100%),1fr))] gap-2">
              <button
                v-for="opt in RESPONSE_VERBOSITY_OPTIONS"
                :key="opt.value"
                type="button"
                :data-testid="`verbosity-option-${opt.value}`"
                :aria-pressed="settingsStore.globalSettings.response_verbosity === opt.value"
                :disabled="settingsStore.isSavingSettings"
                class="flex flex-col items-start gap-1 rounded-[var(--radius-md)] border px-3 py-2 text-left transition-colors disabled:opacity-60"
                :class="
                  settingsStore.globalSettings.response_verbosity === opt.value
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--text-primary)]'
                    : 'border-[var(--border-default)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
                "
                @click="handleSelectVerbosity(opt.value)"
              >
                <span class="flex w-full items-center justify-between text-xs font-semibold">
                  <span>{{ opt.label }}</span>
                  <Check
                    v-if="settingsStore.globalSettings.response_verbosity === opt.value"
                    :size="13"
                    :stroke-width="2"
                    class="shrink-0 text-[var(--accent-primary)]"
                  />
                </span>
                <span class="text-[11px] leading-snug text-[var(--text-muted)]">
                  {{ opt.description }}
                </span>
              </button>
            </div>
            <p class="text-[11px] text-[var(--text-muted)]">
              控制主问答及分支提问时附带的篇幅风格指令，立即作用于后续提问，不改变用户问题原文记录。
            </p>
          </SettingRow>

          <Separator />

          <SettingRow label="按需联网搜索" description="支持搜索的模型可按需查网页，也能结合已授权的附件回答。关闭搜索后仍可读附件，模型问答仍可能联网。">
            <Switch
              :model-value="settingsStore.globalSettings.search_enabled"
              aria-label="切换按需联网搜索"
              @update:model-value="handleToggleSearch"
            />
          </SettingRow>

          <Separator />

          <div class="flex items-center justify-between gap-3">
            <p class="text-xs text-[var(--text-secondary)]">
              恢复回答详略度和搜索默认值，清空标题辅助。若 Harness 默认模型已勾选，同时恢复默认模型与思考强度。
            </p>
            <Button
              variant="outline"
              size="xs"
              :disabled="settingsStore.isSavingSettings"
              @click="handleResetModelSettings"
            >
              <RotateCcw :size="13" :stroke-width="1.75" />
              恢复模型默认
            </Button>
          </div>
        </section>

        <!-- 切换分组时保留尚未保存的程序路径，关闭设置后释放。 -->
        <AccountHarnessPanel
          v-if="viewer && selectedHarness"
          :key="selectedHarness + JSON.stringify(settingsStore.registered.get(selectedHarness)?.features)"
          :harness-id="selectedHarness"
        />
        <KeepAlive v-if="legacy">
          <CodexConnectionSettings
            v-if="activeTab === 'codex'"
            ref="codexConnection"
            @models="sectionTarget = 'models'"
          />
          <OpenCodeSettings v-else-if="activeTab === 'opencode'" @navigate="sectionTarget = $event" />
          <DshSettings v-else-if="activeTab === 'dsh'" @navigate="sectionTarget = $event" />
          <AntigravitySettings
            v-else-if="activeTab === 'antigravity'"
            @navigate="sectionTarget = $event"
          />
          <HarnessDefaults
            v-else-if="activeHarnessTab && 'harnessId' in activeHarnessTab"
            :key="activeHarnessTab.id"
            :harness-id="activeHarnessTab.harnessId"
          />
        </KeepAlive>
        <CodexModelSettings
          v-if="legacy && activeTab === 'codex'"
          :waiting="!codexConnection || codexConnection.loading"
          @connection="sectionTarget = 'connection'"
        />

        <template v-if="legacy && open && activeTab === 'security'">
          <SecuritySettings v-if="isLocalClient" />
          <p v-else class="text-xs text-[var(--text-secondary)]">
            请在运行 CurioTree 服务的电脑上管理安全设置。
          </p>
        </template>

        <!-- 局域网访问 -->
        <section v-if="legacy && activeTab === 'network'" class="space-y-4">
          <SettingRow
            label="开放局域网访问"
            :description="isLocalClient
              ? '同时控制局域网和已配置的公网域名。'
              : '此开关仅可在运行 CurioTree 的电脑上修改。'"
          >
            <Switch
              data-testid="lan-access-switch"
              :model-value="Boolean(settingsStore.globalSettings.lan_access_enabled)"
              :disabled="settingsStore.isSavingSettings || !isLocalClient"
              aria-label="切换局域网访问"
              @update:model-value="handleToggleLanAccess"
            />
          </SettingRow>

          <Separator />

          <div data-testid="lan-urls-box" class="space-y-2.5">
            <div class="flex items-center justify-between gap-2">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">可用局域网地址</h3>
              <Badge :variant="settingsStore.globalSettings.lan_access_enabled ? 'success' : 'default'">
                {{ settingsStore.globalSettings.lan_access_enabled ? '已开放' : '已关闭' }}
              </Badge>
            </div>

            <p
              v-if="lanUrls.length === 0"
              class="rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] px-3.5 py-4 text-center text-xs text-[var(--text-muted)]"
            >
              未检测到可用的 IPv4 局域网地址。
            </p>
            <div v-else class="space-y-2">
              <div
                v-for="url in lanUrls"
                :key="url"
                class="flex items-center justify-between gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3 py-2"
              >
                <code class="truncate font-mono text-xs text-[var(--text-primary)]">{{ url }}</code>
                <Button variant="ghost" size="xs" @click="handleCopyLanUrl(url)">
                  <Copy :size="13" :stroke-width="1.75" />
                  复制
                </Button>
              </div>
            </div>
          </div>
        </section>

        <template v-else-if="legacy && open && activeTab === 'domains'">
          <PublicDomainSettings v-if="isLocalClient" />
          <p v-else class="text-sm text-[var(--text-secondary)]">
            请在运行 CurioTree 的电脑上通过本机地址管理公网域名。
          </p>
        </template>

        <section v-else-if="activeTab === 'archive'" class="space-y-4">
          <p class="text-xs text-[var(--text-secondary)]">
            归档项目会一直保留。恢复后即可在侧栏切换到该项目。
          </p>
          <button
            v-if="directory.archiveError"
            class="text-sm text-[var(--status-danger)]"
            @click="directory.refreshArchive"
          >
            {{ directory.archiveError }} · 点击重试
          </button>
          <p v-else-if="!directory.archived.length" class="text-sm text-[var(--text-muted)]">
            {{ directory.archiveLoading ? '正在读取…' : '暂无已归档项目' }}
          </p>
          <div
            v-for="p in directory.archived"
            :key="p.id"
            class="flex flex-wrap items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] p-3 text-sm"
          >
            <div class="min-w-0 flex-1 basis-36">
              <p class="truncate font-medium" :title="p.title">{{ p.title }}</p>
              <p class="mt-1 text-xs text-[var(--text-muted)]">
                {{ p.tree_count }} 棵树 · {{ p.branch_count }} 个节点 ·
                {{ p.archived_at && formatDateTime(p.archived_at) }}
              </p>
            </div>
            <Button size="sm" variant="outline" @click="actions?.project('restore', p)">恢复</Button>
            <Button
              size="sm"
              variant="ghost"
              class="text-[var(--status-danger)]"
              @click="actions?.project('delete', p)"
              >删除</Button
            >
          </div>
        </section>
        <!-- 数据备份与恢复 -->
        <section v-else-if="activeTab === 'data'" class="space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ viewer ? '我的工作区备份' : '应用内完整备份与恢复' }}</h3>
              <p class="mt-0.5 text-xs text-[var(--text-secondary)]">
                <span v-if="viewer">仅备份本人的工作区，存放在服务电脑上。登录、凭据与系统策略不受影响。</span>
                新备份包含全部项目（含归档）、对话树、分支、新旧回答版本、选区锚点、草稿与已保存的附件原件副本。
              </p>
            </div>
            <Button
              size="sm"
              :disabled="directory.pendingDeletes > 0 || settingsStore.isCreatingBackup"
              @click="handleCreateBackup"
            >
              <Database :size="14" :stroke-width="1.75" />
              {{ settingsStore.isCreatingBackup ? '备份中…' : '立即备份' }}
            </Button>
          </div>

          <p v-if="directory.pendingDeletes" class="text-xs text-[var(--status-warning)]">删除处理中，请在撤销或清理完成后备份或恢复。</p>
          <Separator />
          <div class="space-y-2">
            <div
              v-if="settingsStore.isLoadingBackups"
              class="py-6 text-center text-xs text-[var(--text-muted)]"
            >
              正在加载备份列表…
            </div>
            <div
              v-else-if="settingsStore.backups.length === 0"
              class="rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] py-8 text-center text-xs text-[var(--text-muted)]"
            >
              暂无本地备份，可点击右上角「立即备份」创建快照。
            </div>
            <div
              v-for="item in settingsStore.backups"
              :key="item.id"
              class="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3.5 py-2.5"
            >
              <div class="min-w-0 flex-1 space-y-0.5">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="text-xs font-medium text-[var(--text-primary)]">
                    {{ formatDateTime(item.created_at) }}
                  </span>
                  <Badge :variant="item.compatible ? 'success' : 'danger'">
                    {{ item.compatible ? `兼容 v${item.schema_version}` : '版本不兼容' }}
                  </Badge>
                  <Badge v-if="item.format" variant="default">
                    {{ backupLabel(item) }}
                  </Badge>
                </div>
                <p class="text-[11px] text-[var(--text-secondary)]">
                  {{ item.tree_count }} 棵树 · {{ item.branch_count }} 个分支
                  <template v-if="typeof item.attachment_count === 'number'">
                    · {{ item.attachment_count }} 份附件
                  </template>
                  <span
                    v-if="typeof item.missing_count === 'number' && item.missing_count > 0"
                    class="font-medium text-[var(--status-danger)]"
                  >
                    （缺失 {{ item.missing_count }} 份）
                  </span>
                  · {{ formatBytes(item.size_bytes) }}
                  <span v-if="item.note"> · {{ item.note }}</span>
                </p>
              </div>
              <Button
                variant="outline"
                size="xs"
                :disabled="directory.pendingDeletes > 0 || !item.compatible || choosingRestore || settingsStore.isRestoringBackup"
                @click="chooseRestore(item)"
              >
                <ArchiveRestore :size="13" :stroke-width="1.75" />
                恢复此备份
              </Button>
            </div>
          </div>
        </section>

      <!-- 独立二次确认：恢复应用数据 -->
      <ConfirmDialog
        :open="restoreCandidate !== null"
        :focus-cancel="!!viewer"
        :title="viewer ? '恢复我的备份' : '确认恢复应用数据备份'"
        :description="viewer ? '用所选备份覆盖我的工作区和附件，尚未备份的修改将丢失。登录、凭据和系统策略不会改变。' : '恢复后将用所选备份完整替换当前的数据库与全部附件副本（含对话树、分支、问答历史、草稿及原件），当前尚未备份的变更会被覆盖。取消不会修改任何数据。'"
        :detail="restoreDetail"
        confirm-label="确认覆盖恢复"
        :danger="true"
        :loading="settingsStore.isRestoringBackup"
        @update:open="if (!$event) restoreCandidate = null;"
        @confirm="handleConfirmRestore"
        @cancel="restoreCandidate = null"
      />
    </template>
  </SettingsLayout>
</template>
