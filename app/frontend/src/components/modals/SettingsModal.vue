<script setup lang="ts">
import CodexLogin from '@/components/CodexLogin.vue';
import { computed, ref, watch } from 'vue';
import {
  ArchiveRestore,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Database,
  Keyboard,
  Monitor,
  Moon,
  Palette,
  Pipette,
  PlugZap,
  RefreshCw,
  RotateCcw,
  Save,
  Sun,
  Wifi,
  XCircle,
} from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';
import Input from '@/components/ui/Input.vue';
import Separator from '@/components/ui/Separator.vue';
import Slider from '@/components/ui/Slider.vue';
import Switch from '@/components/ui/Switch.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import AuxiliaryModelSettings from './AuxiliaryModelSettings.vue';
import ConfirmDialog from './ConfirmDialog.vue';
import { pushToast } from '@/lib/toast';
import { formatDateTime } from '@/lib/utils';
import { useSettingsStore } from '@/stores';
import {
  ACCENT_PRESETS,
  CHAT_WIDTH_MAX,
  CHAT_WIDTH_MIN,
  CHAT_WIDTH_PRESETS,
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
}>();

const emit = defineEmits<{
  'update:open': [value: boolean];
  'restored-backup': [];
}>();

type SettingsTab = 'appearance' | 'input' | 'model' | 'connection' | 'network' | 'data';

const settingsStore = useSettingsStore();
const activeTab = ref<SettingsTab>('appearance');

const codexPathInput = ref('');
const acpPathInput = ref('');
const customAccentHexInput = ref(settingsStore.localPrefs.customAccentColor);
const restoreCandidate = ref<BackupRecord | null>(null);

const navItems: Array<{ id: SettingsTab; label: string }> = [
  { id: 'appearance', label: '外观与阅读' },
  { id: 'input', label: '输入' },
  { id: 'model', label: '模型与搜索' },
  { id: 'connection', label: 'Codex 连接' },
  { id: 'network', label: '局域网访问' },
  { id: 'data', label: '数据备份与恢复' },
];

const themeOptions: Array<{ value: ThemeMode; label: string }> = [
  { value: 'dark', label: '深色' },
  { value: 'light', label: '浅色' },
  { value: 'system', label: '跟随系统' },
];

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      codexPathInput.value = settingsStore.globalSettings.codex_path;
      acpPathInput.value = settingsStore.globalSettings.acp_adapter_path;
      customAccentHexInput.value = settingsStore.localPrefs.customAccentColor;
      void settingsStore.loadBackups();
    }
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

const connectionBadge = computed(() => {
  const status = settingsStore.capabilities?.connection_status;
  if (status === 'connected') return { variant: 'success' as const, label: '已连接' };
  if (status === 'error') return { variant: 'danger' as const, label: '连接异常' };
  return { variant: 'danger' as const, label: '未连接' };
});

const authBadge = computed(() => {
  const status = settingsStore.capabilities?.auth_status;
  if (status === 'authenticated') return { variant: 'success' as const, label: '已认证' };
  if (status === 'unauthenticated') return { variant: 'warning' as const, label: '未认证' };
  return { variant: 'default' as const, label: '未知' };
});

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

async function handleSavePaths() {
  try {
    await settingsStore.updateProgramPaths(codexPathInput.value, acpPathInput.value);
    pushToast('程序路径已保存', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存路径失败', { variant: 'danger' });
  }
}

async function handleRecheckConnection() {
  try {
    await settingsStore.updateProgramPaths(codexPathInput.value, acpPathInput.value);
    const res = await settingsStore.recheckConnection();
    pushToast(res.connection_message || '连接检测完成', {
      variant: res.connection_status === 'connected' ? 'success' : 'danger',
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '连接检测失败', { variant: 'danger' });
  }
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
    pushToast('已创建全部学习数据的本地备份', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '创建备份失败', { variant: 'danger' });
  }
}

async function handleConfirmRestore() {
  if (!restoreCandidate.value) return;
  try {
    await settingsStore.restoreBackup(restoreCandidate.value.id);
    restoreCandidate.value = null;
    emit('update:open', false);
    emit('restored-backup');
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '恢复备份失败', { variant: 'danger' });
  }
}
</script>

<template>
  <Dialog
    :open="open"
    title="设置"
    description="偏好修改立即保存，关闭后保持在当前对话位置"
    max-width-class="max-w-3xl"
    @update:open="emit('update:open', $event)"
  >
    <div class="flex flex-col gap-5 sm:min-h-[420px] sm:flex-row">
      <!-- 左侧分组导航 -->
      <nav
        aria-label="设置分组"
        class="flex shrink-0 gap-1 overflow-x-auto pb-1 sm:w-44 sm:flex-col sm:border-r sm:border-[var(--border-default)] sm:pr-3 sm:pb-0"
      >
        <button
          v-for="item in navItems"
          :key="item.id"
          type="button"
          class="flex shrink-0 items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-left text-xs font-medium transition-colors"
          :class="
            activeTab === item.id
              ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
              : 'text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
          "
          @click="activeTab = item.id"
        >
          <Palette v-if="item.id === 'appearance'" :size="15" :stroke-width="1.75" />
          <Keyboard v-else-if="item.id === 'input'" :size="15" :stroke-width="1.75" />
          <Cpu v-else-if="item.id === 'model'" :size="15" :stroke-width="1.75" />
          <PlugZap v-else-if="item.id === 'connection'" :size="15" :stroke-width="1.75" />
          <Wifi v-else-if="item.id === 'network'" :size="15" :stroke-width="1.75" />
          <Database v-else :size="15" :stroke-width="1.75" />
          {{ item.label }}
        </button>
      </nav>

      <!-- 右侧内容面板 -->
      <div class="min-w-0 flex-1 space-y-5">
        <!-- 1. 外观与阅读 -->
        <section v-if="activeTab === 'appearance'" class="space-y-5">
          <div class="space-y-2">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">主题模式</h3>
            <div class="grid grid-cols-3 gap-2">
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
          </div>

          <Separator />

          <!-- 主题色（纯颜色点预设 + 自定义色值） -->
          <div class="space-y-2.5">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">主题色</h3>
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
          </div>

          <Separator />

          <!-- Markdown 显示主题 -->
          <div class="space-y-2.5">
            <div class="flex items-center justify-between">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">Markdown 主题</h3>
              <span
                class="text-xs font-medium text-[var(--accent-primary)]"
                data-testid="active-markdown-theme-label"
              >
                {{ settingsStore.activeMarkdownThemeLabel }}
              </span>
            </div>
            <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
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
                  class="flex flex-wrap items-center gap-1.5"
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
          </div>

          <Separator />

          <!-- 阅读字号（3 档预设 + 12~22px 自定义） -->
          <div class="space-y-2.5">
            <div class="flex items-center justify-between">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">阅读字号</h3>
              <span class="text-xs font-medium text-[var(--accent-primary)]">
                {{ settingsStore.localPrefs.fontSize }}px
              </span>
            </div>
            <div class="flex flex-wrap items-center gap-2">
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
                class="h-8 w-20 text-xs"
                :min="FONT_SIZE_MIN"
                :max="FONT_SIZE_MAX"
                :model-value="settingsStore.localPrefs.fontSize"
                @update:model-value="settingsStore.setFontSize(Number($event) || 15)"
              />
            </div>
          </div>

          <Separator />

          <!-- 对话区宽度（3 档预设 + 560~1200px 自定义） -->
          <div class="space-y-2.5">
            <div class="flex items-center justify-between">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">对话区宽度</h3>
              <span class="text-xs font-medium text-[var(--accent-primary)]">
                {{ settingsStore.localPrefs.chatWidth }}px
              </span>
            </div>
            <div class="flex flex-wrap items-center gap-2">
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
                class="h-8 w-24 text-xs"
                :min="CHAT_WIDTH_MIN"
                :max="CHAT_WIDTH_MAX"
                :step="10"
                :model-value="settingsStore.localPrefs.chatWidth"
                @update:model-value="settingsStore.setChatWidth(Number($event) || 760)"
              />
            </div>
          </div>

          <Separator />

          <div class="flex items-center justify-between gap-3">
            <p class="text-xs text-[var(--text-secondary)]">
              恢复外观、主题色、Markdown 主题、阅读字号、对话宽度与快捷键为默认值（不影响学习数据）。
            </p>
            <Button variant="outline" size="xs" @click="handleResetLocalPrefs">
              <RotateCcw :size="13" :stroke-width="1.75" />
              恢复偏好默认
            </Button>
          </div>
        </section>

        <!-- 2. 输入设置 -->
        <section v-else-if="activeTab === 'input'" class="space-y-4">
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">发送快捷键</h3>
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
        </section>

        <!-- 3. 模型与搜索 -->
        <section v-else-if="activeTab === 'model'" class="space-y-5">
          <div class="space-y-2">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">全局默认模型与思考强度</h3>
            <p class="text-xs text-[var(--text-secondary)]">
              在此或对话输入区、新建子分支抽屉中选定有效组合后，将立即同步到所有学习树的后续提问，不影响排队中或运行中的任务。
            </p>
            <div class="pt-1">
              <ModelEffortPicker
                :model="settingsStore.globalSettings.model"
                :effort="settingsStore.globalSettings.effort"
                @update:model="settingsStore.selectGlobalModel($event)"
                @update:effort="settingsStore.selectGlobalEffort($event)"
              />
            </div>
          </div>

          <Separator />
          <AuxiliaryModelSettings />
          <Separator />

          <div class="space-y-2.5">
            <div class="flex items-center justify-between">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">回答详略度</h3>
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
            </div>
            <div class="grid grid-cols-1 gap-2 sm:grid-cols-3">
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
          </div>

          <Separator />

          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">按需联网搜索</h3>
              <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
                学习模式默认开启。关闭后将不再发起联网搜索工具调用（远程模型问答本身仍可能需要联网）。
              </p>
            </div>
            <Switch
              :model-value="settingsStore.globalSettings.search_enabled"
              aria-label="切换按需联网搜索"
              @update:model-value="handleToggleSearch"
            />
          </div>

          <Separator />

          <div class="flex items-center justify-between gap-3">
            <p class="text-xs text-[var(--text-secondary)]">
              将全局默认模型、思考强度、回答详略度与搜索开关恢复为 Harness 默认值，并清空辅助模型与思考强度。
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

        <!-- 4. Codex 连接 -->
        <section v-else-if="activeTab === 'connection'" class="space-y-4">
          <div class="rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-canvas)] p-3.5 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-2">
                <Badge :variant="connectionBadge.variant">
                  <CheckCircle2 v-if="connectionBadge.variant === 'success'" :size="12" />
                  <XCircle v-else :size="12" />
                  连接：{{ connectionBadge.label }}
                </Badge>
                <Badge :variant="authBadge.variant">
                  认证：{{ authBadge.label }}
                </Badge>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <CodexLogin in-settings />
                <Button
                  variant="outline"
                  size="xs"
                  :disabled="settingsStore.isCheckingConnection || settingsStore.loginPending || settingsStore.signingOut || settingsStore.reusingHostLogin"
                  @click="handleRecheckConnection"
                >
                  <RefreshCw
                    :size="13"
                    :stroke-width="1.75"
                    :class="settingsStore.isCheckingConnection ? 'animate-spin' : ''"
                  />
                  {{ settingsStore.isCheckingConnection ? '检测中…' : '重新检测' }}
                </Button>
              </div>
            </div>

            <p class="text-xs text-[var(--text-secondary)]">
              {{ settingsStore.capabilities?.connection_message || '点击「重新检测」核验本地 Codex 与 ACP 适配器状态。' }}
            </p>
            <div class="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[var(--text-muted)]">
              <span v-if="settingsStore.capabilities?.auth_account">
                账号：{{ settingsStore.capabilities.auth_account }}
              </span>
              <span v-if="settingsStore.capabilities?.checked_at">
                上次检测：{{ formatDateTime(settingsStore.capabilities.checked_at) }}
              </span>
              <span>
                {{
                  settingsStore.capabilities?.auth_mode === 'reuse'
                    ? '当前直接使用本机 Codex CLI 凭据，退出仅断开本应用'
                    : 'CurioTree 独立保存登录状态，退出仅影响本应用'
                }}
              </span>
            </div>
          </div>

          <div class="space-y-3">
            <div class="space-y-1">
              <label class="block text-xs font-medium text-[var(--text-secondary)]">
                Codex 程序路径
              </label>
              <Input
                v-model="codexPathInput"
                placeholder="例如 /usr/local/bin/codex"
              />
            </div>

            <div class="space-y-1">
              <label class="block text-xs font-medium text-[var(--text-secondary)]">
                ACP 适配器路径 / 命令
              </label>
              <Input
                v-model="acpPathInput"
                placeholder="例如 npx @agentclientprotocol/codex-acp"
              />
            </div>

            <div class="flex justify-end">
              <Button
                size="sm"
                :disabled="settingsStore.isSavingSettings"
                @click="handleSavePaths"
              >
                <Save :size="14" :stroke-width="1.75" />
                保存路径
              </Button>
            </div>
          </div>
        </section>

        <!-- 5. 局域网访问 -->
        <section v-else-if="activeTab === 'network'" class="space-y-4">
          <div class="flex items-start justify-between gap-4">
            <div class="space-y-1">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">开放局域网访问</h3>
              <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
                开启后，同一局域网设备可通过下方地址访问当前工作区；关闭后立即拦截新的局域网接口请求并断开已连接的局域网实时同步（仅限本机浏览器修改）。
              </p>
            </div>
            <Switch
              data-testid="lan-access-switch"
              :model-value="settingsStore.globalSettings.lan_access_enabled"
              :disabled="settingsStore.isSavingSettings || !isLocalClient"
              aria-label="切换局域网访问"
              @update:model-value="handleToggleLanAccess"
            />
          </div>

          <p
            v-if="!isLocalClient"
            data-testid="lan-access-local-only-hint"
            class="rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-secondary)]"
          >
            当前正通过非本机地址访问，为防止误断连接，局域网访问开关仅可在启动服务的本机浏览器中修改。
          </p>

          <Alert variant="warning" class="text-xs">
            <span>
              局域网访问与当前工作区共享同一单用户数据且免密码访问，同一局域网设备可查看与操作所有学习树（Codex 登录与退出仍仅限本机执行）；关闭后前端页面端口仍保留监听，但所有数据接口与实时同步均不可用。
            </span>
          </Alert>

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
              未检测到非回环 IPv4 局域网地址，当前仅本机可访问。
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

        <!-- 6. 数据备份与恢复 -->
        <section v-else-if="activeTab === 'data'" class="space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">应用内完整备份与恢复</h3>
              <p class="mt-0.5 text-xs text-[var(--text-secondary)]">
                备份包含全部学习树、分支、新旧回答版本、选区锚点、草稿与已保存的附件原件副本。
              </p>
            </div>
            <Button
              size="sm"
              :disabled="settingsStore.isCreatingBackup"
              @click="handleCreateBackup"
            >
              <Database :size="14" :stroke-width="1.75" />
              {{ settingsStore.isCreatingBackup ? '备份中…' : '立即备份' }}
            </Button>
          </div>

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
                    {{ item.format === 'sqlite_v1' ? '旧版单库（无附件）' : '整套备份（含附件）' }}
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
                :disabled="!item.compatible || settingsStore.isRestoringBackup"
                @click="restoreCandidate = item"
              >
                <ArchiveRestore :size="13" :stroke-width="1.75" />
                恢复此备份
              </Button>
            </div>
          </div>
        </section>
      </div>
    </div>

    <!-- 独立二次确认：恢复学习数据 -->
    <ConfirmDialog
      :open="restoreCandidate !== null"
      title="确认恢复学习数据备份"
      description="恢复后将用所选备份完整替换当前的数据库与全部附件副本（含学习树、分支、问答历史、草稿及原件），当前尚未备份的变更会被覆盖。取消不会修改任何数据。"
      :detail="
        restoreCandidate
          ? `备份时间：${formatDateTime(restoreCandidate.created_at)}（${restoreCandidate.tree_count} 棵树 / ${restoreCandidate.branch_count} 个分支 / 整套大小 ${formatBytes(restoreCandidate.size_bytes)} / ${restoreCandidate.attachment_count ?? 0} 份附件${(restoreCandidate.missing_count ?? 0) > 0 ? `，其中缺失 ${restoreCandidate.missing_count} 份` : ''}）。${restoreCandidate.format === 'sqlite_v1' ? '该备份为旧版无附件单库格式，恢复后附件集将为空。' : ''}恢复成功后将清空本地缓存、关闭已打开预览、重建实时连接并重新加载学习树与草稿。`
          : ''
      "
      confirm-label="确认覆盖恢复"
      :danger="true"
      :loading="settingsStore.isRestoringBackup"
      @update:open="if (!$event) restoreCandidate = null;"
      @confirm="handleConfirmRestore"
      @cancel="restoreCandidate = null"
    />
  </Dialog>
</template>
