<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { Download, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Select from '@/components/ui/Select.vue';
import type { CodexCommand, CodexState, DownloadSource } from '@/types/codex';

const props = defineProps<{ state: CodexState; disabled: boolean; installing: boolean }>();
const emit = defineEmits<{ command: [value: CodexCommand] }>();
const job = computed(() => props.state.installation);
const bytesPerSecond = ref<number | null>(null);
const samples: { time: number; bytes: number }[] = [];
watch(job, (next, previous) => {
  // Count only new reusable bytes. Never extrapolate progress while the network stalls.
  if (
    next.stage !== 'downloading' ||
    next.detail ||
    previous?.task_id !== next.task_id ||
    previous?.source !== next.source ||
    previous?.downloaded > next.downloaded
  ) {
    samples.length = 0;
    bytesPerSecond.value = null;
  }
  if (next.stage !== 'downloading' || next.detail) return;
  const now = performance.now();
  samples.push({ time: now, bytes: next.downloaded });
  while (samples.length > 1 && samples[0].time < now - 2000) samples.shift();
  const elapsed = now - samples[0].time;
  bytesPerSecond.value =
    elapsed > 0 ? ((next.downloaded - samples[0].bytes) * 1000) / elapsed : null;
});
const lines = [
  { value: 'auto', label: '自动' },
  { value: 'domestic_first', label: '国内优先' },
  { value: 'official', label: '仅官方源' },
];
const routes = { official: '官方源', domestic: '国内镜像', cache: '本机缓存' };
const stages = {
  idle: '',
  preparing: '正在检查现有程序',
  downloading: '正在下载',
  verifying: '正在校验',
  installing: '正在安装',
  checking: '正在复检',
  completed: '安装完成',
  failed: '安装失败',
  cancelled: '已取消下载',
};
const details = {
  switching: '正在比较线路',
  reconnecting: '正在重连',
  discarded: '缓存未通过校验，正在重新下载',
};
const messages: Record<string, string> = {
  INSTALL_SPACE: '磁盘空间不足，请释放空间后重试。',
  INSTALL_NETWORK: '无法完成下载，请检查网络或切换线路后重试。',
  INSTALL_INTEGRITY: '文件完整性校验失败，未执行该文件。请切换线路或重试。',
  INSTALL_PERMISSION: '无法写入应用目录，请检查权限或指定已安装的程序。',
  INSTALL_UNSUPPORTED: '当前系统或架构暂无兼容的安装包，请手动指定程序。',
  INSTALL_CHECK_FAILED: '新程序未通过复检，请检查系统兼容性或指定其他程序。',
  PROGRAM_CHANGED: '安装期间程序选择已变化，已保留最新选择。',
  PROGRAM_SETTINGS: '本机设置保存失败，请检查应用目录的权限。',
  BRANCH_BUSY: 'Codex 正在运行，请等待当前任务或登录结束后重试。',
};
const needsCli = computed(
  () => props.state.program.status !== 'ready' && !props.state.candidates.length,
);
const needsAdapter = computed(() => props.state.adapter.status !== 'ready');
const target = computed(() => (needsCli.value ? 'cli' : 'adapter'));
const visible = computed(() => needsCli.value || needsAdapter.value || props.installing);
const retry = computed(
  () => job.value.target === target.value && ['failed', 'cancelled'].includes(job.value.stage),
);
const bytes = computed(() => {
  if (!needsCli.value) return props.state.adapter_size;
  if (props.state.cli_size == null) return null;
  return props.state.cli_size + (needsAdapter.value ? props.state.adapter_size : 0);
});
const ratio = computed(() =>
  job.value.total ? Math.min(job.value.downloaded / job.value.total, 1) : null,
);
const caption = computed(() =>
  job.value.detail ? details[job.value.detail] : stages[job.value.stage],
);
function size(value: number) {
  return value < 1024 ** 2
    ? Math.floor(value / 1024) + ' KiB'
    : (Math.floor((value / 1024 ** 2) * 10) / 10).toFixed(1) + ' MiB';
}
function setLine(value: string) {
  emit('command', {
    action: 'download-source',
    data: { download_source: value as DownloadSource },
  });
}
</script>

<template>
  <div v-if="visible" class="space-y-2 border-t border-[var(--border-default)] pt-3">
    <template v-if="installing">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span role="status" class="font-medium text-[var(--text-primary)]">
          {{ caption }} ·
          {{
            job.target === 'cli'
              ? needsAdapter
                ? 'Codex CLI 和连接组件'
                : 'Codex CLI'
              : 'ACP 连接组件'
          }}
        </span>
        <Button
          v-if="job.cancellable && job.task_id"
          size="xs"
          variant="outline"
          :disabled="disabled"
          @click="emit('command', { action: 'install/cancel', data: { task_id: job.task_id } })"
          >取消下载</Button
        >
      </div>
      <p v-if="job.restarted && job.detail !== 'discarded'" class="text-[var(--status-warning)]">
        文件未通过校验，已清除损坏部分并重新下载。
      </p>
      <div
        v-if="job.stage === 'downloading' || job.total"
        role="progressbar"
        aria-label="下载进度"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-valuenow="ratio == null ? undefined : Math.floor(ratio * 100)"
        class="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]"
      >
        <div
          :key="job.task_id"
          class="h-full rounded-full bg-[var(--accent-primary)]"
          :class="
            ratio === null
              ? 'w-1/3 motion-safe:animate-pulse'
              : 'motion-safe:transition-[width] motion-safe:duration-300 motion-safe:ease-linear'
          "
          :style="ratio === null ? undefined : { width: ratio * 100 + '%' }"
        />
      </div>
      <div class="flex flex-wrap justify-between gap-1 text-[var(--text-secondary)]">
        <span>
          {{ job.source ? routes[job.source] + ' · ' : '' }}
          <template v-if="bytesPerSecond !== null">{{ size(bytesPerSecond) }}/s · </template>
          关闭设置后继续安装
        </span>
        <span class="tabular-nums">
          {{ size(job.downloaded) }}<template v-if="job.total"> / {{ size(job.total) }}</template>
          <strong v-if="ratio != null" class="ml-2 text-[var(--text-primary)]"
            >{{ Math.floor(ratio * 100) }}%</strong
          >
        </span>
      </div>
    </template>
    <template v-else>
      <p v-if="job.stage === 'failed'" role="alert" class="text-[var(--status-danger)]">
        {{ messages[job.error || ''] || '安装未完成，请重试或指定已安装的程序。' }}
      </p>
      <p v-if="retry && job.stage === 'cancelled'" role="status">
        已取消下载，已保留 {{ size(job.downloaded) }}。
      </p>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <Button
          size="sm"
          :disabled="disabled || (needsCli && !state.installable)"
          @click="emit('command', { action: 'install', data: { target } })"
        >
          <RefreshCw v-if="retry" :size="14" /><Download v-else :size="14" />
          {{
            retry
              ? job.stage === 'cancelled'
                ? '继续下载'
                : '重试安装'
              : needsCli
                ? '下载安装 Codex CLI'
                : '准备连接组件'
          }}
        </Button>
        <label class="flex items-center gap-1.5">
          下载线路
          <Select
            :model-value="state.download_source"
            :options="lines"
            :disabled="disabled"
            aria-label="Codex 下载线路"
            @update:model-value="setLine"
          />
        </label>
      </div>
      <p v-if="needsCli && !state.cli_size" class="text-[var(--text-secondary)]">
        {{ messages.INSTALL_UNSUPPORTED }}
      </p>
      <p v-else class="text-[var(--text-secondary)]">
        {{
          needsCli
            ? 'Codex CLI ' + state.cli_version + (needsAdapter ? ' 和连接组件' : '')
            : '仅下载 ACP 连接组件'
        }}
        <template v-if="bytes"> · {{ size(bytes) }}</template> · 仅供 CurioTree 使用，不修改系统
        PATH
      </p>
    </template>
  </div>
</template>
