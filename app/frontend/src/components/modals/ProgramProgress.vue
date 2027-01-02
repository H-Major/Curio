<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import type { Installation } from '@/types/versions';
import { names, parts, size, versionMessages } from '@/lib/versions';

const tr = useDisplayText();

const props = withDefaults(
  defineProps<{
    job: Installation;
    disabled: boolean;
    installing: boolean;
    canCheckUpdates?: boolean;
    compact?: boolean;
  }>(),
  { canCheckUpdates: true },
);
function failure(code: string | null) {
  if (!props.canCheckUpdates) {
    if (code === 'INSTALL_MISSING') return '安装包已下架，请稍后重试。';
    if (code === 'INSTALL_INCOMPATIBLE') return '当前版本不兼容，请选择其他可用程序。';
  }
  return versionMessages[code || ''] || '操作未完成，请重试或改用已安装的程序。';
}
const emit = defineEmits<{ cancel: [task: string] }>();
const job = computed(() => props.job);
const attempt = computed(() => job.value.attempts?.at(-1));
const target = computed(() =>
  attempt.value ? names(attempt.value.versions) : parts[job.value.target],
);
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
const routes = { official: '官方源', domestic: '国内镜像', cache: '本机缓存' };
const stages = {
  idle: '',
  preparing: '正在检查现有程序',
  downloading: '正在下载',
  verifying: '正在校验',
  installing: '正在安装',
  checking: '正在检查',
  waiting_idle: '等待当前对话结束',
  switching: '正在切换版本',
  completed: '安装完成',
  failed: '安装失败',
  cancelled: '已取消下载',
};
const details = {
  switching: '正在自动选择更快的线路',
  repacking: '安装包有变动，正在重新计算进度',
  reconnecting: '网络中断，正在重连',
  discarded: '本地缓存校验失败，正在重新下载',
};
const ratio = computed(() =>
  job.value.total ? Math.min(job.value.downloaded / job.value.total, 1) : null,
);
const caption = computed(() =>
  job.value.detail ? details[job.value.detail] : stages[job.value.stage],
);
</script>

<template>
  <div v-if="job.stage !== 'idle'" class="space-y-2 text-xs leading-relaxed">
    <p v-if="job.reason && attempt" class="text-[var(--status-warning)]">
      {{ job.reason === 'INSTALL_MISSING' ? '原安装包已下架' : '原版本不兼容' }}，{{
        installing ? '正在自动改用备选版本' : '已尝试备选版本'
      }}
      {{ target }}（需下载 {{ size(attempt.total) }}）。
    </p>
    <template v-if="installing">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span role="status" class="font-medium text-[var(--text-primary)]">
          {{ tr(caption) }}<template v-if="!compact"> · {{ target }}</template>
        </span>
        <Button
          v-if="!compact && job.cancellable && job.task_id"
          size="xs"
          variant="outline"
          :disabled="disabled"
          @click="emit('cancel', job.task_id)"
        >
          {{ job.stage === 'waiting_idle' ? '取消等待' : '取消下载' }}
        </Button>
      </div>
      <template v-if="compact">
        <progress
          aria-label="安装进度"
          class="block h-1.5 w-full accent-[var(--accent-primary)]"
          :value="job.stage === 'downloading' ? (ratio ?? undefined) : undefined"
        />
        <span v-if="job.stage === 'downloading' && ratio !== null" class="tabular-nums">
          {{ Math.floor(ratio * 100) }}% ·
        </span>
        <span>{{ tr('可在后台继续安装') }}</span>
      </template>
      <p v-else-if="job.stage === 'waiting_idle'" class="text-[var(--text-secondary)]">
        等正在进行的登录和对话结束后再自动切换，不会打断当前对话。
      </p>
      <template v-else-if="job.operation !== 'rollback'">
        <p v-if="job.restarted && job.detail !== 'discarded'" class="text-[var(--status-warning)]">
          下载文件校验失败，已清理损坏部分并重新下载。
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
            :key="job.task_id ? job.task_id + (job.attempt || 0) : undefined"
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
            关闭设置后仍会继续
          </span>
          <span class="tabular-nums">
            {{ size(job.downloaded) }}<template v-if="job.total"> / {{ size(job.total) }}</template>
            <strong v-if="ratio != null" class="ml-2 text-[var(--text-primary)]"
              >{{ Math.floor(ratio * 100) }}%</strong
            >
          </span>
        </div>
      </template>
    </template>
    <template v-else-if="job.stage === 'failed'">
      <p role="alert" class="text-[var(--status-danger)]">
        {{ failure(job.error) }}
      </p>
      <ul v-if="job.attempts?.length > 1" class="text-[var(--text-secondary)]">
        <li v-for="(item, index) in job.attempts" :key="index">
          {{ names(item.versions) }} ·
          {{
            item.error === 'INSTALL_MISSING'
              ? '安装包已下架'
              : item.error === 'INSTALL_INCOMPATIBLE'
                ? '版本不兼容'
                : item.error
                  ? failure(item.error)
                  : '未完成'
          }}
        </li>
      </ul>
    </template>
    <p v-else-if="job.stage === 'cancelled'" role="status" class="text-[var(--text-secondary)]">
      {{
        job.operation !== 'install'
          ? '已取消切换，原版本仍在使用'
          : job.source === 'cache' && !job.task_id
            ? '发现上次未完成的下载'
            : '已取消安装'
      }}<template v-if="job.downloaded">，已保留 {{ size(job.downloaded) }}</template
      >。
    </p>
    <p
      v-else-if="job.stage === 'completed' && job.error === 'INSTALL_REFRESH'"
      role="status"
      class="text-[var(--status-warning)]"
    >
      {{ target }} · {{ versionMessages.INSTALL_REFRESH }}
    </p>
    <p v-else-if="job.stage === 'completed'" role="status" class="text-[var(--status-success)]">
      {{
        job.operation === 'rollback'
          ? '已退回上一版'
          : job.operation === 'update'
            ? '更新完成'
            : '安装完成，检测通过'
      }}
      · {{ target }}
    </p>
  </div>
</template>
