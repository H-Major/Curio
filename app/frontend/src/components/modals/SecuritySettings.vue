<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { Download, RefreshCw, ShieldCheck } from 'lucide-vue-next';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import Select from '@/components/ui/Select.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { manageSandbox, useSettingsStore } from '@/stores/settings';
import type { SandboxCommand, SandboxHarness, SandboxState } from '@/types/sandbox';

const settings = useSettingsStore();
const state = ref<SandboxState>();
const busy = ref(false);
const checking = ref(false);
const error = ref('');
let sequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
const systems = {
  linux: 'Linux',
  wsl2: 'Linux · WSL2',
  macos: 'macOS',
  windows: 'Windows',
  other: '其他系统',
};
const statuses = {
  checking: '检测中',
  ready: '可用',
  missing: '未安装',
  incompatible: '不兼容',
  restricted: '系统限制',
  error: '检测失败',
};
const stages = {
  idle: '',
  downloading: '下载中',
  verifying: '校验中',
  authorizing: '请在系统窗口中授权',
  installing: '安装中',
  checking: '复检中',
  completed: '安装完成，检测通过',
  failed: '安装失败',
  cancelled: '已取消下载',
};
const sources = {
  domestic: '国内镜像',
  official: '官方源',
  system: '系统软件源',
  cache: '本机缓存',
  bundled: '随应用提供',
};
const nextRun = {
  sandbox: '在沙箱中运行',
  direct: '直接运行',
  blocked: '暂不可运行',
  native: '由程序管理',
};
const messages: Record<string, string> = {
  INSTALL_NETWORK: '下载中断，请换一条下载线路或稍后重试。',
  INSTALL_INTEGRITY: '下载的文件校验不通过，已停止安装。',
  INSTALL_DENIED: '已取消系统授权，原来的设置未改动。',
  INSTALL_UNSUPPORTED: '当前系统不支持自动安装，请在运行 CurioTree 的电脑上手动安装组件后再点检测。',
  INSTALL_AUTH_UNAVAILABLE: '无法弹出系统授权窗口，请在运行 CurioTree 的电脑上手动安装组件后再点检测。',
  INSTALL_CHECK_FAILED: '安装后检测没通过，请检查系统限制。',
  INSTALL_FAILED: '安装未完成，请检查系统授权和网络后重试。',
  SIGNATURE_FAILED: '组件安全校验失败，已停止运行。',
  PROGRAM_INCOMPATIBLE: '当前程序暂不支持系统沙箱。',
  NO_COMPATIBLE_COMPONENT: '当前系统没有可用的沙箱组件。',
  SYSTEM_RESTRICTED: '系统限制了沙箱运行，调整系统环境后再点重新检测。',
  PROBE_FAILED: '暂时无法确认沙箱状态，请点重新检测。',
};
const modes = [
  { value: 'auto', label: '自动' },
  { value: 'off', label: '关闭' },
];
const lines = [
  { value: 'domestic_first', label: '国内镜像优先' },
  { value: 'official', label: '官方源' },
];
const installation = computed(() => state.value?.installation);
const installing = computed(
  () =>
    !!installation.value &&
    !['idle', 'completed', 'cancelled', 'failed'].includes(installation.value.stage),
);
const installLabel = computed(() => {
  if (state.value?.platform === 'windows') return '一键配置 AppContainer';
  if (state.value?.platform === 'macos') return '一键安装沙箱组件';
  return '一键安装 Bubblewrap';
});
const managed = computed(
  () => state.value?.harnesses.filter((h) => h.protection === 'system') ?? [],
);
const invalid = computed(() => managed.value.some((h) => h.reason === 'PREFERENCES_INVALID'));
const direct = computed(() =>
  managed.value.some(
    (h) => h.next_run === 'direct' || h.direct_tasks > 0 || h.direct_processes > 0,
  ),
);
function current(h: SandboxHarness) {
  return (
    [
      h.sandbox_tasks
        ? h.sandbox_tasks + ' 个任务在沙箱中运行'
        : h.sandbox_processes && h.sandbox_processes + ' 个进程在沙箱中运行',
      h.direct_tasks
        ? h.direct_tasks + ' 个任务直接运行'
        : h.direct_processes && h.direct_processes + ' 个进程直接运行',
    ]
      .filter(Boolean)
      .join('，') || '尚未运行'
  );
}

async function request(command: SandboxCommand = { action: 'status' }) {
  clearTimeout(timer);
  const id = ++sequence;
  const saving = command.action !== 'status';
  const previous = state.value;
  if (saving) {
    busy.value = true;
    checking.value =
      command.action === 'check' || (command.action === 'save' && command.data.mode === 'auto');
    if (command.action === 'save' && previous) {
      state.value = { ...previous, ...command.data };
    }
  }
  if (saving || !previous) error.value = '';
  try {
    const result = await manageSandbox(command);
    if (id !== sequence) return;
    const finished = installing.value && result.installation.stage === 'completed';
    state.value = result;
    if (saving || finished) void settings.refreshCapabilities().catch(() => {});
  } catch {
    if (id !== sequence) return;
    state.value = previous;
    if (!state.value) error.value = '安全设置加载失败，请重新检测。';
    else if (saving)
      error.value = command.action === 'save' ? '保存失败，已恢复原选择。' : '操作未完成，请重试。';
  } finally {
    if (id === sequence) {
      busy.value = false;
      checking.value = false;
      if (state.value) timer = setTimeout(() => void request(), installing.value ? 750 : 2500);
    }
  }
}
onMounted(() => void request());
onBeforeUnmount(() => {
  ++sequence;
  clearTimeout(timer);
});
</script>

<template>
  <section
    class="space-y-4 text-xs leading-relaxed text-[var(--text-secondary)]"
    aria-label="安全设置"
  >
    <div class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1">
      <h3 class="flex items-center gap-1.5 text-sm font-semibold text-[var(--text-primary)]">
        <ShieldCheck :size="16" class="shrink-0 text-[var(--accent-primary)]" /> Harness 系统沙箱
      </h3>
      <Select
        v-if="state"
        :model-value="invalid ? '' : state.mode"
        :placeholder="invalid ? '请选择' : ''"
        :options="modes"
        :disabled="busy"
        aria-label="Harness 系统沙箱"
        class="w-24"
        @update:model-value="
          request({ action: 'save', data: { mode: $event === 'off' ? 'off' : 'auto' } })
        "
      />
      <p class="col-span-2">用于没有自带沙箱的 Harness。选「自动」会优先开启沙箱保护本机文件。</p>
    </div>
    <p v-if="error" role="alert" class="text-[var(--status-danger)]">{{ error }}</p>
    <p v-if="invalid" role="alert" class="text-[var(--status-danger)]">
      无法读取之前保存的安全设置，请重新选择运行方式，下载线路将恢复为国内镜像优先。
    </p>
    <div v-if="!state" role="status">
      <Button v-if="error" variant="outline" size="sm" @click="request()">重新加载</Button>
      <span v-else>正在读取安全设置…</span>
    </div>
    <template v-else>
      <div
        class="divide-y divide-[var(--border-default)] rounded-[var(--radius-lg)] border border-[var(--border-default)] px-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2 py-3">
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-medium text-[var(--text-primary)]">{{
                state.component.name === 'unknown' ? '系统沙箱' : state.component.name
              }}</span>
              <Badge :variant="state.component.status === 'ready' ? 'success' : 'default'">{{
                statuses[state.component.status]
              }}</Badge>
            </div>
            <p class="mt-1">运行环境 · {{ systems[state.platform] }}</p>
          </div>
          <Button
            variant="outline"
            size="sm"
            :disabled="busy || installing"
            @click="request({ action: 'check' })"
          >
            <RefreshCw :size="13" :class="{ 'motion-safe:animate-spin': checking }" />
            {{ checking ? '检测中…' : '重新检测' }}
          </Button>
          <p v-if="state.component.reason" class="w-full">
            {{ messages[state.component.reason] ?? '当前系统暂不支持此组件。' }}
          </p>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-2 py-3">
          <span class="font-medium text-[var(--text-primary)]">下载线路</span>
          <Select
            :model-value="state.download_source"
            :options="lines"
            :disabled="busy || installing || invalid"
            aria-label="沙箱组件下载线路"
            class="w-28"
            @update:model-value="
              request({
                action: 'save',
                data: { download_source: $event === 'official' ? 'official' : 'domestic_first' },
              })
            "
          />
        </div>
        <div
          v-if="state.component.installable && !installing && !invalid"
          class="flex flex-wrap items-center justify-between gap-2 py-3"
        >
          <p class="min-w-40 flex-1">
            {{
              state.component.name === 'Bubblewrap'
                ? '通过系统软件库安装到这台电脑，可能需要你在系统弹窗里授权。'
                : '为当前用户配置沙箱组件，可能需要你在系统弹窗里授权。'
            }}
          </p>
          <Button size="sm" :disabled="busy" @click="request({ action: 'install' })">
            <Download :size="14" />{{ installLabel }}
          </Button>
        </div>
        <div
          v-if="installation && installation.stage !== 'idle'"
          role="status"
          class="space-y-2 py-3"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span
              >{{ stages[installation.stage]
              }}<template v-if="installation.source">
                · {{ sources[installation.source] }}</template
              ></span
            >
            <Button
              v-if="installation.cancellable"
              variant="outline"
              size="xs"
              :disabled="busy"
              @click="request({ action: 'install/cancel' })"
              >取消下载</Button
            >
          </div>
          <progress
            v-if="installation.stage === 'downloading' && installation.total"
            aria-label="沙箱组件下载进度"
            class="h-1.5 w-full accent-[var(--accent-primary)]"
            :value="installation.downloaded"
            :max="installation.total"
          />
          <p v-if="installation.error" class="text-[var(--status-danger)]">
            {{ messages[installation.error] ?? messages.INSTALL_FAILED }}
          </p>
        </div>
      </div>
      <div class="space-y-3" aria-live="polite">
        <div v-for="item in managed" :key="item.harness_id" class="space-y-1">
          <div class="flex flex-wrap items-center justify-between gap-1">
            <h4 class="font-semibold text-[var(--text-primary)]">
              {{ harnessLabel(item.harness_id) }}
            </h4>
            <Badge :variant="item.next_run === 'sandbox' ? 'accent' : 'default'"
              >新任务{{ nextRun[item.next_run] }}</Badge
            >
          </div>
          <p>{{ current(item) }}</p>
          <p v-if="item.reason && messages[item.reason]">{{ messages[item.reason] }}</p>
          <p>
            局域网调用 · {{ item.lan_paused ? '已暂停，原授权已保留' : '遵循局域网开关和连接授权' }}
          </p>
        </div>
        <p v-if="direct" class="rounded-[var(--radius-md)] bg-[var(--bg-subtle)] px-3 py-2">
          直接运行时，程序可能访问当前用户有权访问的文件和网络。
        </p>
        <dl class="space-y-2 border-t border-[var(--border-default)] pt-3">
          <div class="flex flex-wrap justify-between gap-1">
            <dt class="font-medium text-[var(--text-primary)]">Codex</dt>
            <dd>由 Codex 自行管理</dd>
          </div>
          <div class="flex flex-wrap justify-between gap-1">
            <dt class="font-medium text-[var(--text-primary)]">附件读取</dt>
            <dd>{{ state.reader_ready ? '沙箱安全读取可用' : '沙箱读取不可用' }}</dd>
          </div>
        </dl>
      </div>
    </template>
  </section>
</template>
