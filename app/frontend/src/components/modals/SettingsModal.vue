<script setup lang="ts">
import { isDesktopWindow } from '@/lib/desktopWindow';
import {useControls} from '@/remote/controller'
const remote=useControls()
import VoiceInputSettings from '@/components/settings/VoiceInputSettings.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { useWaitPhase } from '@/composables/useWaitPhase';
import {
  harnessSectionKey,
  type HarnessSectionName,
} from '@/composables/useConnectionSettings';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { CHATS } from '@/engine/catalog';
import { computed, defineAsyncComponent, nextTick, provide, ref, watch } from 'vue';
import {
  ArchiveRestore,
  FolderInput,
  RefreshCw,
  ClipboardCheck,
  KeyRound,
  KeySquare,
  Users,
  ListChecks,
  Check,
  ChevronDown,
  Cpu,
  Database,
  Globe,
  Keyboard,
  Monitor,
  Moon,
  Palette,
  Pipette,
  PlugZap,
  RotateCcw,
  Sun,
} from 'lucide-vue-next';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import { useAuthStore } from '@/stores/auth';
import type { SettingsTarget } from '@/composables/useSettingsNavigation';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import AccountHarnessPanel from '@/components/settings/AccountHarnessPanel.vue';
import PreferenceConflict from '@/components/settings/PreferenceConflict.vue';
import ClientUpdateCard from '@/components/settings/ClientUpdateCard.vue';
import MyAccount from '@/components/settings/MyAccount.vue';
import SettingsLayout from '@/components/settings/SettingsLayout.vue';
import SettingRow from '@/components/settings/SettingRow.vue';
import ApprovalSettings from '@/components/settings/ApprovalSettings.vue';
import Input from '@/components/ui/Input.vue';
import Separator from '@/components/ui/Separator.vue';
import Slider from '@/components/ui/Slider.vue';
import Switch from '@/components/ui/Switch.vue';
import BranchSummarySettings from './BranchSummarySettings.vue';
import AuxiliaryModelSettings from './AuxiliaryModelSettings.vue';
import HarnessIcon from './HarnessIcon.vue';
import ConfirmDialog from './ConfirmDialog.vue';
import { localHttpOnly } from '@/lib/publicDomains';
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
  alreadyVisible?: boolean;
  startArchived?: boolean;
  connectionTarget?: SettingsTarget;
}>();

const emit = defineEmits<{
  'update:open': [value: boolean];
}>();

const auth = useAuthStore();
const viewer = computed(() => auth.view?.state === 'authenticated' ? auth.view : undefined);
const desktop = isDesktopWindow();
const canUpdate = computed(() =>
  viewer.value?.entry === 'local' && viewer.value.permissions.includes('host.update'),
);
const updatePage = computed(() => desktop && canUpdate.value);
const admin = computed(() => viewer.value?.user.role === 'admin');
const demo = computed(
  () => viewer.value?.user.role === 'demo' && viewer.value.permissions.includes('demo.preview'),
);
const DemoPreview = defineAsyncComponent(() => import('@/components/settings/DemoPreview.vue'));
const previewTabs = ['demo', 'audit', 'acceptance', 'data', 'account', 'public'];
const localAdmin = computed(() => admin.value && viewer.value?.entry === 'local' && viewer.value.permissions.includes('host.manage'));
const DemoSettings = defineAsyncComponent(() => import('@/components/settings/DemoSettings.vue'));
const AuditPanel = defineAsyncComponent(() => import('@/components/settings/AuditPanel.vue'));
const AcceptanceSettings = defineAsyncComponent(() => import('@/components/settings/AcceptanceSettings.vue'));
const ImportProjects = defineAsyncComponent(() => import('@/components/settings/ImportProjects.vue'));
const ApiKeySettings = defineAsyncComponent(() => import('@/components/settings/ApiKeySettings.vue'));
const RemoteSettings = defineAsyncComponent(()=>import('@/remote/RemoteSettings.vue'));
const PublicAccess = defineAsyncComponent(() => import('@/components/settings/PublicAccess.vue'));

const allItems = [
  { id: 'appearance', label: '外观与阅读', icon: Palette },
  { id: 'model', label: '模型与搜索', icon: Cpu },
  { id: 'api-keys', label: 'API Key 管理', icon: KeySquare },
  { id: 'harness', label: 'Harness 设置', icon: PlugZap },
  { id: 'import-projects', label: '导入项目', icon: FolderInput },
  { id: 'input', label: '输入与语音', icon: Keyboard },
  { id: 'account', label: '本地访问密码', icon: KeyRound },
  { id: 'demo', label: '体验模式', icon: Users },
  { id: 'public', label: remote?'远程连接':'远程访问', icon: Globe },
  { id: 'archive', label: '已归档内容', icon: ArchiveRestore },
  { id: 'data', label: '备份与恢复', icon: Database },
  { id: 'audit', label: '登录与操作记录', icon: ListChecks },
  { id: 'acceptance', label: 'Harness 版本验收', icon: ClipboardCheck },
] as const;

type NavId = (typeof allItems)[number]['id'];
function visible(id: NavId) {
  if (id === 'demo' && localHttpOnly()) return false;
  if (id === 'acceptance' && __RUN_MODE__ !== 'development') return false;
  if (demo.value && previewTabs.includes(id)) return true;
  const can = viewer.value?.permissions;
  switch (id) {
    case 'account': return !!viewer.value && !remote?.manage;
    case 'demo': return admin.value && can?.includes('demo.manage');
    case 'audit': return admin.value && can?.includes('audit.read');
    case 'public': return localAdmin.value || !!remote?.manage;
    case 'api-keys': return admin.value && can?.includes('harness.manage');
    case 'import-projects': return admin.value;
    case 'harness': return harnessTabs.value.length > 0;
    case 'acceptance': return admin.value && can?.includes('harness.manage') && acceptanceTabs.value.length > 0;
    default: return true;
  }
}
const settingsStore = useSettingsStore();
const navItems = computed(() => allItems
  .filter(({ id }) => visible(id))
  .map(item => item.id === 'input' && !settingsStore.localSpeech ? { ...item, label: '输入' } : item));
const harnessExpanded = ref(true);
const sectionTarget = ref<HarnessSectionName>();
provide(harnessSectionKey, sectionTarget);
const harnessTabs = computed(() => (settingsStore.accountCapabilities?.harnesses ?? []).map(h => ({
  id: `provider-${h.harness_id}` as const,
  harnessId: h.harness_id,
  label: h.display_name,
  icon: h.icon_key,
})));
type SettingsTab = 'updates' | Exclude<NavId, 'harness'> | (typeof harnessTabs.value)[number]['id'];
const acceptanceTabs = computed(() => harnessTabs.value.filter(tab => tab.harnessId !== 'fake'));
const acceptanceChoice = ref<string>();

const savePhase = useWaitPhase(() => settingsStore.savingSince);
const activeTab = ref<SettingsTab>('appearance');
const { isMobile } = useSidebarLayout();
// 普通进入先不挂载上次的面板。详情返回菜单时保留本次的表单和滚动位置。
const mobileMenu = ref<'initial' | 'back'>();
const detailVisible = computed(() => props.open && !mobileMenu.value);
watch(isMobile, () => {
  mobileMenu.value = undefined;
});
const directory = useProjectStore();
const actions = useCatalogActions();
const activeHarnessTab = computed(() =>
  harnessTabs.value.find((tab) => tab.id === activeTab.value),
);
const currentNav = computed(() => {
  if (mobileMenu.value === 'initial') return;
  return activeHarnessTab.value && !harnessExpanded.value ? 'harness' : activeTab.value;
});
const navigation = ref<HTMLElement>();
const pageTitle = computed(
  () => activeTab.value === 'updates'
    ? (updatePage.value ? '客户端更新' : undefined)
    : activeHarnessTab.value?.label ?? navItems.value.find((item) => item.id === activeTab.value)?.label,
);
const selectedHarness = computed(() => {
  const tab = activeHarnessTab.value;
  return tab?.harnessId;
});
watch(pageTitle, (title) => {
  if (!title && props.open) activeTab.value = 'appearance';
});
function revealNav(selector = '[aria-current="page"]') {
  const nav = navigation.value;
  const target = nav?.querySelector<HTMLElement>(selector);
  if (!nav || !target) return;
  target.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
}
watch(currentNav, () => revealNav(), { flush: 'post' });
// 导航尺寸变化时，当前子项也应可见。
watch(navigation, (nav, _, cleanup) => {
  if (!nav || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(() => revealNav());
  observer.observe(nav);
  cleanup(() => observer.disconnect());
});

function returnToMenu() {
  sectionTarget.value = undefined;
  mobileMenu.value = 'back';
}

function chooseCategory(id: NavId | SettingsTab) {
  if (id === 'harness') {
    harnessExpanded.value = !harnessExpanded.value;
    if (harnessExpanded.value && !activeHarnessTab.value) {
      void nextTick(() => revealNav('#harness-settings-tabs'));
    }
    return;
  }
  sectionTarget.value = undefined;
  activeTab.value = id;
  mobileMenu.value = undefined;
}

function openHarness(id: (typeof harnessTabs.value)[number]['id']) {
  harnessExpanded.value = true;
  activeTab.value = id;
  const descriptor = selectedHarness.value && settingsStore.registered.get(selectedHarness.value);
  sectionTarget.value =
    (descriptor && descriptor.features.connections === 'single') ||
    settingsStore.harness(selectedHarness.value)?.models.length
    ? 'models'
    : 'connection';
}

const tabClass = (selected: boolean) => [
  'flex items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-left text-sm w-full cursor-pointer transition-colors duration-150 [overflow-wrap:anywhere]',
  selected
    ? 'bg-[var(--control-selected)] text-[var(--text-primary)] font-medium'
    : 'text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]',
];

const customAccentHexInput = ref(settingsStore.localPrefs.customAccentColor);
const restoreCandidate = ref<BackupRecord | null>(null);

function backupLabel(item: BackupRecord) {
  if ((item.missing_count ?? 0) > 0) return '完整备份（部分附件丢失）';
  if (item.attachment_count == null) return '完整备份';
  return item.attachment_count > 0 ? '完整备份（含附件）' : '完整备份（不含附件）';
}

const restoreDetail = computed(() => {
  const item = restoreCandidate.value;
  if (!item) return '';
  const count = item.attachment_count;
  const missing = item.missing_count ?? 0;
  const attachments = count == null ? '附件数量未知' : `${count} 个附件`;
  const warning = count != null && count <= missing ? '恢复后会清空现有附件。' : '';
  const summary = [
    `${item.tree_count} 个对话`,
    `${item.branch_count} 个分支`,
    attachments + (missing > 0 ? `（丢失 ${missing} 个）` : ''),
    formatBytes(item.size_bytes),
  ].join(' · ');
  return (
    warning +
    `备份时间：${formatDateTime(item.created_at)}（${summary}）。` +
    '恢复后会自动刷新页面并重新加载所有对话和草稿。'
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
    if (isOpen) {
      mobileMenu.value =
        isMobile.value && !props.startArchived && !props.connectionTarget ? 'initial' : undefined;
      harnessExpanded.value = true;
      sectionTarget.value = undefined;
      if (props.startArchived) activeTab.value = 'archive';
      else if (props.connectionTarget) {
        const target = props.connectionTarget;
        const selected =
          typeof target === 'string'
            ? target
            : 'page' in target
              ? target.page
              : harnessTabs.value.find(tab => tab.harnessId === target.harness)?.id;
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

// 先确定本次入口，避免只打开菜单时加载上次的列表。
watch(
  () => detailVisible.value && activeTab.value === 'archive',
  (open) => {
    directory.archiveOpen = open;
    if (open) void directory.refreshArchive();
  },
  { immediate: true },
);

// 等待本机会话就绪，进入备份分组时再读列表。
watch(
  () => detailVisible.value && activeTab.value === 'data' && !demo.value && settingsStore.isInitialized && !!viewer.value,
  (visible, _, cleanup) => {
    if (!visible) return;
    let active = true;
    cleanup(() => {
      active = false;
    });
    void settingsStore.loadBackups(() => active).catch((err) => {
      if (active)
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

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

async function handleToggleSearch(enabled: boolean) {
  try {
    await settingsStore.setSearchEnabled(enabled);
    pushToast(enabled ? '已开启联网搜索' : '已关闭联网搜索', { variant: 'info' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '更新搜索开关失败', { variant: 'danger' });
  }
}

async function handleSelectVerbosity(verbosity: ResponseVerbosity) {
  try {
    await settingsStore.setResponseVerbosity(verbosity);
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '更新回答篇幅失败', { variant: 'danger' });
  }
}

async function handleResetModelSettings() {
  try {
    await settingsStore.resetGlobalSettingsToDefault();
    pushToast('已恢复模型与搜索的默认设置', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '恢复默认设置失败', { variant: 'danger' });
  }
}

function handleResetLocalPrefs() {
  settingsStore.resetLocalPreferences();
  pushToast('已恢复默认外观、字号、宽度和发送快捷键', { variant: 'success' });
}

async function handleCreateBackup() {
  try {
    await settingsStore.createBackup();
    pushToast('已创建我的数据备份', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '创建备份失败', { variant: 'danger' });
  }
}

function chooseRestore(item: BackupRecord) {
  if (!admin.value || auth.masked || !detailVisible.value || activeTab.value !== 'data' || settingsStore.isRestoringBackup) return;
  restoreCandidate.value = item;
}

async function handleConfirmRestore() {
  if (!admin.value || auth.masked || !restoreCandidate.value || settingsStore.isRestoringBackup) return;
  try {
    await settingsStore.restoreBackup(restoreCandidate.value.id);
    restoreCandidate.value = null;
  } catch (err) {
    restoreCandidate.value = null;
    pushToast(err instanceof Error ? err.message : '恢复备份失败', { variant: 'danger' });
  }
}
</script>

<template>
  <SettingsLayout
    v-if="open && viewer"
    :page="activeTab"
    :title="pageTitle"
    :menu="mobileMenu"
    :already-visible="alreadyVisible"
    @menu="returnToMenu"
    @dismiss-menu="mobileMenu = undefined"
    @back="emit('update:open', false)"
    @reveal="revealNav()"
  >
    <template #navigation>
      <p v-if="remote" class="truncate px-3 py-2 text-xs text-[var(--text-muted)]">{{remote.manage?'远端电脑 · ':''}}{{remote.name()}}</p>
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
            @click="chooseCategory(item.id)"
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
          <Transition name="curio-fade">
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
                @click="chooseCategory(tab.id)"
              >
                <HarnessIcon :harness="tab.icon" :size="17" />
                {{ tab.label }}
              </button>
            </div>
          </Transition>
        </div>
      </nav>
    </template>
    <template #footer>
      <button
        v-if="updatePage"
        type="button"
        class="shrink-0 min-h-11"
        :class="tabClass(currentNav === 'updates')"
        :aria-current="currentNav === 'updates' ? 'page' : undefined"
        @click="chooseCategory('updates')"
      >
        <RefreshCw :size="17" :stroke-width="1.75" />检查更新
      </button>
    </template>
    <template #default="{ titleActions }">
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
        <DemoPreview
          v-if="demo && (selectedHarness || previewTabs.includes(activeTab))"
          :tab="activeTab"
          :harness="selectedHarness"
        />
        <MyAccount v-if="!demo && viewer && activeTab === 'account'" :view="viewer">
          <template #updates>
            <ClientUpdateCard v-if="!desktop && canUpdate" />
          </template>
        </MyAccount>
        <ClientUpdateCard
          v-if="updatePage && activeTab === 'updates'"
          standalone
          :visible="detailVisible"
        />
        <DemoSettings
          v-if="admin && activeTab === 'demo' && visible('demo')"
          @network="chooseCategory('public')"
        />
        <AuditPanel v-if="!demo && activeTab === 'audit' && visible('audit')" />
        <section v-if="!demo && activeTab === 'acceptance' && visible('acceptance')" class="space-y-4">
          <p class="text-sm text-[var(--text-secondary)]">
            这里供开发者测试和发布新版本。日常安装、登录和使用模型无需执行验收。
          </p>
          <AcceptanceSettings v-model="acceptanceChoice" :tabs="acceptanceTabs" />
        </section>
        <template v-if="activeTab==='public' && remote">
          <RemoteSettings @navigate="emit('update:open',false)"/>
          <details v-if="localAdmin" class="mt-6 text-sm">
            <summary class="mb-4 cursor-pointer">单机自建 HTTPS 域名与内网穿透</summary>
            <PublicAccess />
          </details>
        </template>
        <PublicAccess v-else-if="activeTab === 'public' && localAdmin" />
        <p v-if="activeTab==='appearance' && remote?.manage" class="mb-4 text-sm text-[var(--text-secondary)]">外观设置应用于当前设备。</p>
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
                    ? 'border-[var(--control-outline)] bg-[var(--control-selected)] text-[var(--text-primary)]'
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
                class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] ring-1 ring-inset ring-[var(--border-strong)]/45 transition-transform duration-150 ease-[var(--ease-standard)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--control-outline)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--bg-canvas)]"
                :class="
                  settingsStore.localPrefs.accentColor === preset.id
                    ? 'scale-105 ring-2 ring-[var(--text-primary)] ring-offset-2 ring-offset-[var(--bg-canvas)]'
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
                class="relative inline-flex h-7 w-7 cursor-pointer items-center justify-center overflow-hidden rounded-full ring-1 ring-inset ring-[var(--border-strong)]/45 transition-transform duration-150 ease-[var(--ease-standard)] hover:scale-105 focus-within:ring-2 focus-within:ring-[var(--control-outline)] focus-within:ring-offset-2 focus-within:ring-offset-[var(--bg-canvas)]"
                :class="
                  settingsStore.localPrefs.accentColor === 'custom'
                    ? 'scale-105 ring-2 ring-[var(--text-primary)] ring-offset-2 ring-offset-[var(--bg-canvas)]'
                    : ''
                "
                :style="{ backgroundColor: settingsStore.localPrefs.customAccentColor }"
              >
                <Pipette
                  :size="12"
                  :stroke-width="2"
                  class="text-white drop-shadow-xs"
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
                aria-label="自定义主题色代码"
                data-testid="custom-accent-hex"
                placeholder="颜色代码"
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
                    ? 'border-[var(--control-outline)] bg-[var(--control-selected)] text-[var(--text-primary)]'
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
                    class="shrink-0 text-[var(--text-primary)]"
                  />
                </div>
                <div
                  :data-markdown-theme-swatch="mdTheme.id"
                  :data-testid="`markdown-theme-palette-${mdTheme.id}`"
                  class="flex flex-wrap items-center gap-1 @[400px]:gap-1.5"
                  aria-hidden="true"
                >
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-heading-1)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="一级标题"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-heading-2)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="二级标题"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-heading-3)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="三级标题"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-strong)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="加粗强调"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-inline-code-text)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="行内代码"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-blockquote-border)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="引用块"
                  />
                  <span
                    class="h-3 w-3 rounded-full bg-[var(--md-marker)] ring-1 ring-inset ring-[var(--border-strong)]/40"
                    title="列表标记"
                  />
                  <span
                    class="h-3 w-3 rounded-full ring-1 ring-inset ring-[var(--border-strong)]/40"
                    :class="mdTheme.id === 'paper' ? 'bg-[var(--text-secondary)]' : 'bg-[var(--md-link)]'"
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
                class="h-8 w-20 text-xs text-[var(--accent-primary)]"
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
                class="h-8 w-24 text-xs text-[var(--accent-primary)]"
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
              恢复默认的外观、字号、宽度和发送快捷键，不会影响你的对话和数据。
            </p>
            <Button variant="outline" size="xs" @click="handleResetLocalPrefs">
              <RotateCcw :size="13" :stroke-width="1.75" />
              恢复默认设置
            </Button>
          </div>
        </section>

        <!-- 2. 输入设置 -->
        <section v-else-if="activeTab === 'input'" class="space-y-4">
          <SettingRow v-if="!isMobile" label="发送快捷键" wide>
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
                <span class="text-xs font-medium text-[var(--text-primary)]">
                  Enter 发送，Shift + Enter 换行
                </span>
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
                <span class="text-xs font-medium text-[var(--text-primary)]">
                  Ctrl / Cmd + Enter 发送，Enter 换行
                </span>
              </label>
            </div>
          </SettingRow>
          <SettingRow
            label="引导对话"
            description="回答还没结束时，新消息会优先补充到当前回答。无法引导或关闭此项时，新消息按顺序排队。"
          >
            <label class="flex cursor-pointer items-center gap-2 text-sm">
              <input
                type="checkbox"
                class="size-4 accent-[var(--accent-primary)]"
                :checked="settingsStore.localPrefs.defaultSteer"
                @change="settingsStore.setDefaultSteer(($event.target as HTMLInputElement).checked)"
              />
              默认引导
            </label>
          </SettingRow>
          <VoiceInputSettings v-if="viewer && settingsStore.localSpeech && detailVisible" :admin="admin" />
        </section>

        <!-- 3. 模型与搜索 -->
        <section v-else-if="activeTab === 'model'" class="space-y-4">
          <div v-if="viewer" class="flex flex-wrap gap-3">
            <button v-for="tab in harnessTabs" :key="tab.id" type="button" class="text-left text-xs text-[var(--text-primary)] hover:underline" @click="openHarness(tab.id)">前往 {{ tab.label }} 设置</button>
          </div>
          <AuxiliaryModelSettings />
          <BranchSummarySettings />
          <Separator />

          <SettingRow label="回答篇幅" wide>
            <template #value>
              <span
                class="text-xs font-medium text-[var(--text-primary)]"
                data-testid="active-verbosity-label"
              >
                {{
                  RESPONSE_VERBOSITY_OPTIONS.find(
                    (opt) => opt.value === settingsStore.globalSettings.response_verbosity,
                  )?.label ?? '默认'
                }}
              </span>
            </template>
            <div class="grid grid-cols-4 gap-1.5">
              <button
                v-for="opt in RESPONSE_VERBOSITY_OPTIONS"
                :key="opt.value"
                type="button"
                :data-testid="`verbosity-option-${opt.value}`"
                :aria-pressed="settingsStore.globalSettings.response_verbosity === opt.value"
                :disabled="settingsStore.isSavingSettings"
                class="flex flex-col items-start gap-1 rounded-[var(--radius-md)] border px-2 py-2 text-left transition-colors disabled:opacity-60"
                :class="
                  settingsStore.globalSettings.response_verbosity === opt.value
                    ? 'border-[var(--control-outline)] bg-[var(--control-selected)] text-[var(--text-primary)]'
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
                    class="shrink-0 text-[var(--text-primary)]"
                  />
                </span>
                <span class="text-[11px] leading-snug text-[var(--text-muted)]">
                  {{ opt.description }}
                </span>
              </button>
            </div>
            <p class="text-[11px] text-[var(--text-muted)]">
              只影响之后发送的问题，提问时也可以临时切换。
            </p>
          </SettingRow>

          <Separator />

          <SettingRow label="按需联网搜索" description="开启后，允许 Harness 在处理问题和附件时按需搜索网页。关闭后只停用网页搜索，不影响读附件，使用云端模型本身仍需联网。">
            <Switch
              :model-value="settingsStore.globalSettings.search_enabled"
              aria-label="切换按需联网搜索"
              @update:model-value="handleToggleSearch"
            />
          </SettingRow>

          <Separator />

          <ApprovalSettings :demo="demo" />

          <Separator />

          <div class="flex items-center justify-between gap-3">
            <p class="text-xs text-[var(--text-secondary)]">
              恢复自动审批、默认回答篇幅、联网搜索与默认模型，并清空「自动起标题」设置。
            </p>
            <Button
              variant="outline"
              size="xs"
              :disabled="settingsStore.isSavingSettings"
              @click="handleResetModelSettings"
            >
              <RotateCcw :size="13" :stroke-width="1.75" />
              恢复默认设置
            </Button>
          </div>
        </section>

        <ImportProjects
          v-if="activeTab === 'import-projects' && admin && open && mobileMenu !== 'initial'"
          :key="viewer?.session.id"
        />
        <ApiKeySettings
          v-if="activeTab === 'api-keys' && visible('api-keys')"
          :key="viewer?.session.id"
          @open-harness="openHarness(`provider-${$event}`)"
        />

        <!-- 切换分组时保留尚未保存的程序路径，关闭设置后释放。 -->
        <AccountHarnessPanel
          v-if="!demo && viewer && selectedHarness"
          :key="selectedHarness + JSON.stringify(settingsStore.registered.get(selectedHarness)?.features)"
          :harness-id="selectedHarness"
          :title-actions="titleActions"
          @keys="chooseCategory('api-keys')"
        />
        <section v-else-if="activeTab === 'archive'" class="space-y-4">
          <div v-if="directory.archiveLoading && !directory.archived.length && !directory.archivedChats.length" aria-busy="true">
            <ContentSkeleton />
          </div>
          <p
            v-else-if="!directory.archiveUnavailable && !directory.archived.length && !directory.archivedChats.length"
            class="text-sm text-[var(--text-muted)]"
          >
            暂无已归档内容
          </p>
          <h3 v-if="directory.archived.length" class="text-sm font-medium">项目</h3>
          <div
            v-for="p in directory.archived"
            :key="p.id"
            class="flex flex-wrap items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] p-3 text-sm"
          >
            <div class="min-w-0 flex-1 basis-36">
              <p class="truncate font-medium" :title="p.title">{{ p.title }}</p>
              <p class="mt-1 text-xs text-[var(--text-muted)]">
                {{ p.tree_count }} 个对话 · {{ p.branch_count }} 个分支 ·
                {{ p.archived_at && formatDateTime(p.archived_at) }}
              </p>
            </div>
            <Button
              v-if="admin && (p.development || p.has_terminals)"
              size="sm"
              variant="outline"
              @click="actions?.project('tools', p)"
            >终端记录</Button>
            <Button size="sm" variant="outline" @click="actions?.project('restore', p)">恢复到侧栏</Button>
            <Button
              size="sm"
              variant="ghost"
              class="text-[var(--status-danger)]"
              @click="actions?.project('delete', p)"
              >删除</Button
            >
          </div>
          <h3 v-if="directory.archivedChats.length" class="text-sm font-medium">聊天</h3>
          <div
            v-for="chat in directory.archivedChats"
            :key="chat.id"
            class="flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] p-3 text-sm"
          >
            <p class="min-w-0 flex-1 truncate" :title="chat.title">{{ chat.title }}</p>
            <Button size="sm" variant="outline" @click="actions?.moveChat(chat, CHATS)">恢复到侧栏</Button>
          </div>
        </section>
        <!-- 备份与恢复 -->
        <section v-else-if="!demo && activeTab === 'data'" class="space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">我的数据备份</h3>
              <p class="mt-0.5 text-xs text-[var(--text-secondary)]">
                <span v-if="viewer">只备份你的个人数据，保存在运行 Curio 的电脑上，不影响登录状态、账号密钥和系统设置。</span>
                备份包含你的全部项目（含已归档）、对话、分支、历史回答、草稿和附件。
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

          <p v-if="directory.pendingDeletes" class="text-xs text-[var(--status-warning)]">有项目正在等待彻底删除，请先撤销或等几秒完成后再备份/恢复。</p>
          <Separator />
          <div class="space-y-2">
            <div
              v-if="settingsStore.isLoadingBackups && !settingsStore.backups.length"
              aria-busy="true"
              class="py-3"
            >
              <ContentSkeleton />
            </div>
            <div
              v-else-if="settingsStore.backups.length === 0"
              class="rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] py-8 text-center text-xs text-[var(--text-muted)]"
            >
              还没有备份，点右上角「立即备份」就能存一份。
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
                    {{ item.compatible ? '可恢复' : '版本不兼容' }}
                  </Badge>
                  <Badge v-if="item.format" variant="default">
                    {{ backupLabel(item) }}
                  </Badge>
                </div>
                <p class="text-[11px] text-[var(--text-secondary)]">
                  {{ item.tree_count }} 个对话 · {{ item.branch_count }} 个分支
                  <template v-if="typeof item.attachment_count === 'number'">
                    · {{ item.attachment_count }} 个附件
                  </template>
                  <span
                    v-if="typeof item.missing_count === 'number' && item.missing_count > 0"
                    class="font-medium text-[var(--status-danger)]"
                  >
                    （丢失 {{ item.missing_count }} 个）
                  </span>
                  · {{ formatBytes(item.size_bytes) }}
                  <span v-if="item.note"> · {{ item.note }}</span>
                </p>
              </div>
              <Button
                variant="outline"
                size="xs"
                :disabled="directory.pendingDeletes > 0 || !item.compatible || settingsStore.isRestoringBackup"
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
        :focus-cancel="true"
        title="恢复我的备份"
        description="将用这份备份覆盖你当前的全部对话和附件，之后的新修改会丢失。登录状态、账号密钥和系统设置不受影响。"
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
