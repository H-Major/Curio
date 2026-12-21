<script setup lang="ts">
import {
  computed,
  nextTick,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  onMounted,
  ref,
  watch,
} from 'vue';
import { ArrowUp, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore, useUsageStore } from '@/stores';
import { manageOpenCode } from '@/stores/settings';
import HarnessSection from '@/components/settings/HarnessSection.vue';
import type { HarnessSectionName } from '@/composables/useConnectionSettings';
import type { OpenCodeCommand, OpenCodeState } from '@/types/opencode';
import ProgramSettings from './ProgramSettings.vue';
import ProviderSettings from './ProviderSettings.vue';
import ModelCatalog from './ModelCatalog.vue';

const emit = defineEmits<{ navigate: [section: HarnessSectionName] }>();
const settings = useSettingsStore();
const usage = useUsageStore();
const state = ref<OpenCodeState>();
const path = ref('');
const progress = ref('');
const error = ref('');
const alert = ref<HTMLElement>();
const authorization = ref<HTMLElement>();
const providers = ref<InstanceType<typeof ProviderSettings>>();
const catalog = ref<InstanceType<typeof ModelCatalog>>();
const loginPending = computed(() => state.value?.login.state === 'pending');
watch(
  loginPending,
  (pending) => {
    if (pending && active) authorization.value?.scrollIntoView?.({ block: 'nearest' });
  },
  { flush: 'post' },
);
const busy = computed(
  () =>
    !!progress.value ||
    !!state.value?.installing ||
    loginPending.value ||
    settings.isSavingSettings,
);
const ready = computed(
  () =>
    !!state.value &&
    (state.value.local ? !!state.value.version : state.value.enabled) &&
    !state.value.error &&
    (state.value.enabled || !state.value.connections.length),
);
const enabledProviders = computed(() => state.value?.connections.filter((c) => c.enabled) ?? []);

function viewModels(id: string) {
  if (catalog.value && settings.harness('opencode')?.models.some((m) => m.connection_id === id)) {
    catalog.value.view(id);
  } else {
    emit('navigate', 'models');
  }
}

const progressLabel = {
  status: '正在读取连接…',
  check: '正在检测程序和模型…',
  install: '正在准备安装…',
  'download-source': '正在保存下载线路…',
  'install/cancel': '正在取消…',
  program: '正在更新程序设置…',
  connect: '正在读取可用模型…',
  import: '正在导入服务商并检测模型…',
  efforts: '正在保存思考强度…',
  login: '正在申请授权…',
  cancel: '正在取消授权…',
  share: '正在更新局域网权限…',
  disconnect: '正在删除服务商…',
  activate: '正在更新服务商状态…',
};
let active = false;
let timer: ReturnType<typeof setTimeout> | undefined;

// A local policy change can revoke access while this panel remains open on
// another device. Read the filtered state without triggering a CLI check.
watch(
  () => settings.capabilities,
  async (_, __, invalidate) => {
    if (!active || state.value?.local !== false) return;
    let current = true;
    invalidate(() => (current = false));
    const next = await manageOpenCode({ action: 'status' }).catch(() => null);
    if (current && active && next && !next.local) state.value = next;
  },
);

watch(
  error,
  (message) => {
    if (message && active) alert.value?.scrollIntoView?.({ block: 'nearest' });
  },
  { flush: 'post' },
);

// The server owns downloads. Reading snapshots also catches another local window's task.
let generation = 0;
function trackDownload() {
  clearTimeout(timer);
  if (!active || !state.value?.local || loginPending.value) return;
  const ticket = ++generation;
  timer = setTimeout(
    async () => {
      try {
        const previous = state.value;
        const next = await manageOpenCode({ action: 'status' });
        if (!active || generation !== ticket || progress.value) return;
        state.value = next;
        if (path.value === previous?.path) path.value = next.path;
        if (previous?.installing && !next.installing) await settings.refreshCapabilities();
      } catch {
        // Keep the last confirmed task visible through a transient connection loss.
      } finally {
        if (generation === ticket) trackDownload();
      }
    },
    state.value.installing ? 350 : 5000,
  );
}

async function run(command: OpenCodeCommand, polling = false): Promise<boolean> {
  if (progress.value) return false;
  clearTimeout(timer);
  if (!polling) {
    progress.value =
      command.action === 'program' && command.data.candidate_id
        ? '正在验证桌面端内置程序…'
        : progressLabel[command.action];
  }
  generation++;
  error.value = '';
  try {
    const previous = state.value;
    const next = await manageOpenCode(command);
    if (polling && (!active || !loginPending.value)) return false;
    state.value = next;
    if (
      !previous ||
      (command.action === 'program' &&
        (command.data.path !== undefined || command.data.candidate_id)) ||
      command.action === 'install' ||
      path.value === previous.path
    )
      path.value = next.path;
    if (next.installing && next.login.state !== 'pending') return true;
    if (next.login.state === 'pending') {
      if (active) timer = setTimeout(() => void run({ action: 'status' }, true), 1500);
    } else {
      if (polling && next.login.state !== 'complete') {
        error.value =
          next.login.state === 'expired'
            ? '授权已超时，请重试。'
            : '未能连接工作区，请重新授权或改用 Key。';
      }
      for (const c of next.connections) if (c.quota) usage.applyQuota(c.quota);
      await settings.refreshCapabilities();
      if (
        command.action === 'connect' ||
        command.action === 'import' ||
        ((polling || command.action === 'login') && next.login.state === 'complete')
      ) {
        const added = next.connections.find(
          (c) => !previous?.connections.some((old) => old.id === c.id),
        );
        if (added && active) {
          await nextTick();
          providers.value?.showConfigured(added.id);
        }
      }
    }
    return true;
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法读取 OpenCode，请重试。';
    if (active && loginPending.value)
      timer = setTimeout(() => void run({ action: 'status' }, true), 3000);
    return false;
  } finally {
    if (!polling) progress.value = '';
    if (!loginPending.value) trackDownload();
  }
}

async function activate() {
  if (active) return;
  active = true;
  if (!(await run({ action: 'status' }))) return;
  if (active && state.value?.local && !state.value.version && !state.value.error && !busy.value) {
    await run({ action: 'check' });
  }
}

function deactivate() {
  active = false;
  generation++;
  clearTimeout(timer);
  if (state.value) state.value.login = { state: 'idle', url: null };
}
onMounted(activate);
onActivated(activate);
onDeactivated(deactivate);
onBeforeUnmount(deactivate);
</script>

<template>
  <div class="text-xs text-[var(--text-primary)]" data-testid="opencode-settings">
    <HarnessSection name="connection">
      <template #actions>
        <Button
          v-if="state?.local"
          variant="outline"
          size="xs"
          :disabled="busy"
          @click="run({ action: 'check' })"
        >
          <RefreshCw
            :size="12"
            :class="{ 'motion-safe:animate-spin': progress === progressLabel.check }"
          />
          重新检测
        </Button>
      </template>
      <p v-if="progress" role="status" class="text-[var(--text-secondary)]">{{ progress }}</p>
      <div
        v-if="error"
        ref="alert"
        role="alert"
        class="leading-relaxed text-[var(--status-danger)]"
      >
        {{ error }}
        <Button v-if="!state" size="xs" variant="outline" @click="run({ action: 'status' })"
          >重试</Button
        >
      </div>

      <template v-if="state">
        <p v-if="!state.local" class="leading-relaxed text-[var(--text-secondary)]">
          连接、服务商和模型显示请在运行 CurioTree 的电脑上管理。局域网设备只能使用已允许的服务商。
        </p>
        <ProgramSettings
          v-model:path="path"
          :state="state"
          :busy="busy"
          :version-busy="!!progress"
          :ready="ready"
          @run="run"
          @providers="emit('navigate', 'providers')"
        />
      </template>
    </HarnessSection>
    <template v-if="state">
      <HarnessSection name="providers">
        <div
          v-if="state.local && !ready && !progress"
          class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--bg-subtle)] p-3"
        >
          <span>{{
            state.desktop_candidate
              ? '已找到 OpenCode 桌面端，请先选择是否使用。'
              : state.version
                ? '请先启用 OpenCode。'
                : '请先安装或检测 OpenCode。'
          }}</span>
          <Button size="xs" variant="outline" @click="emit('navigate', 'connection')">
            前往连接 <ArrowUp :size="12" />
          </Button>
        </div>
        <div
          v-if="loginPending"
          ref="authorization"
          class="space-y-2 rounded-lg bg-[var(--bg-subtle)] p-3"
          role="status"
        >
          <p v-if="!state.login.url">正在获取授权地址…</p>
          <template v-else>
            <p>请在 OpenCode 网页上完成授权并选择工作区。请勿将授权码发给他人。</p>
            <code v-if="state.login.code" class="block select-all text-base font-semibold">{{
              state.login.code
            }}</code>
            <a
              :href="state.login.url"
              target="_blank"
              rel="noopener noreferrer"
              class="mr-2 text-[var(--accent-primary)] underline"
              >打开授权页 ↗</a
            >
          </template>
          <Button
            size="xs"
            variant="outline"
            :disabled="!!progress"
            @click="run({ action: 'cancel' })"
            >取消授权</Button
          >
        </div>

        <ProviderSettings
          ref="providers"
          :state="state"
          :busy="busy"
          :ready="ready"
          :error="error"
          :submit="run"
          @clear-error="error = ''"
          @models="viewModels"
        />
      </HarnessSection>
      <HarnessSection name="models" :waiting="!!progress && !enabledProviders.length">
        <template #actions>
          <Button
            v-if="state.local && ready && state.connections.length"
            variant="outline"
            size="xs"
            :disabled="busy"
            @click="run({ action: 'check' })"
          >
            <RefreshCw
              :size="12"
              :class="{ 'motion-safe:animate-spin': progress === progressLabel.check }"
            />
            刷新模型
          </Button>
        </template>
        <ModelCatalog
          v-if="!progress || enabledProviders.length"
          ref="catalog"
          :connections="enabledProviders"
          :submit="run"
          :providers="state.providers"
          :disabled="busy || !ready || !state.local"
          :readonly="!state.local"
          @providers="emit('navigate', 'providers')"
        />
      </HarnessSection>
    </template>
  </div>
</template>
