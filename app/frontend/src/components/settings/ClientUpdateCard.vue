<script setup lang="ts">
import { computed, inject, watch } from 'vue';
import { ArrowUpRight, RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import { updatesKey } from '@/composables/useClientUpdates';
import { officialWebsite } from '@/lib/projectLinks';
import { formatDateTime } from '@/lib/utils';

const props = defineProps<{ standalone?: boolean; visible?: boolean }>();
const updates = inject(updatesKey, null);
const current = computed(() => updates?.state.value);
const checking = computed(() => current.value?.checking || updates?.pending.value === '/check');
const canCheck = computed(
  () =>
    !updates?.pending.value &&
    !checking.value &&
    (!current.value || current.value.actions.includes('check')),
);
// 窄窗返回菜单会保留详情组件，仅在重新进入时检查，不随快照变化重复触发。
watch(
  () => props.standalone && props.visible,
  (entered) => {
    if (entered && canCheck.value) void updates?.check();
  },
  { immediate: true },
);
const mb = (amount: number) => (amount / 1024 / 1024).toFixed(1) + ' MB';
const feedback = computed(() => {
  const s = current.value;
  if (!updates) return '';
  if (updates.warning.value) return updates.warning.value;
  if (checking.value || !s) return '正在检查正式版…';
  if (s.error)
    return (
      s.error.message +
      (s.error.details?.required_bytes ? ' 还需 ' + mb(s.error.details.required_bytes) : '')
    );
  if (s.phase === 'preparing' || s.phase === 'installing') return '正在准备安装…';
  if (s.phase === 'ready') return '已下载 v' + s.candidate?.version;
  if (updates.downloading.value)
    return (
      (s.download?.wait_reason ? '等待恢复下载' : '正在下载') +
      ' v' +
      s.candidate?.version +
      ' · ' +
      mb(s.download?.received_bytes ?? 0) +
      ' / ' +
      mb(s.candidate?.size_bytes ?? 0)
    );
  if (s.check_error) return s.check_error.message;
  if (s.candidate)
    return (s.phase === 'paused' ? '下载已暂停' : '有新版本') + ' v' + s.candidate.version;
  if (s.check_result === 'current') return '没有更新的正式版';
  return '';
});
</script>
<template>
  <section
    v-if="updates && (current || standalone)"
    class="space-y-4 rounded-[var(--radius-lg)] border border-[var(--border-default)] p-4 text-sm"
    aria-label="客户端更新"
  >
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h3 v-if="!standalone" class="font-medium">客户端更新</h3>
        <p v-if="current" class="mt-1 text-xs text-[var(--text-secondary)]">
          当前版本 v{{ current.current_version
          }}<template v-if="current.last_checked_at">
            · 上次检查 {{ formatDateTime(current.last_checked_at) }}</template
          >
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" :disabled="!canCheck" @click="updates.check">
          <RefreshCw :size="14" :class="{ 'animate-spin': checking }" />
          {{ checking ? '检查中…' : '检查更新' }}
        </Button>
        <a
          :href="officialWebsite"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-[var(--radius-md)] border border-[var(--border-default)] px-3 text-xs font-medium hover:bg-[var(--bg-subtle)]"
        >
          <ArrowUpRight :size="14" />打开官网
        </a>
      </div>
    </div>
    <div v-if="current" class="flex items-center justify-between gap-3">
      <div>
        <p>自动下载更新</p>
        <p class="mt-1 text-xs text-[var(--text-secondary)]">
          有新的正式版时在后台下载。
        </p>
      </div>
      <Switch
        aria-label="自动下载更新"
        :model-value="current.auto_download"
        :disabled="!!updates.pending.value || !current.actions.includes('set_auto_download')"
        @update:model-value="updates.toggle"
      />
    </div>
    <div v-if="current" class="flex items-center justify-between gap-3">
      <div>
        <p>自动安装更新</p>
        <p class="mt-1 text-xs text-[var(--text-secondary)]">
          下载完成且工作区空闲时，倒计时 15 秒后安装并重启 Curio。可选择稍后安装。
        </p>
      </div>
      <Switch
        aria-label="自动安装更新"
        :model-value="current.auto_install"
        :disabled="!!updates.pending.value || !current.actions.includes('set_auto_install')"
        @update:model-value="updates.toggleInstall"
      />
    </div>
    <div
      v-if="feedback || current?.candidate"
      class="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-default)] pt-3"
    >
      <div class="min-w-0 flex-1 text-xs text-[var(--text-secondary)]">
        <p role="status">{{ feedback }}</p>
        <progress
          v-if="current && updates.downloading.value"
          :value="updates.percent.value"
          max="100"
          aria-label="安装包下载进度"
          class="mt-2 block h-1.5 w-full accent-[var(--accent-primary)]"
        />
        <a
          v-if="current?.candidate"
          :href="current.candidate.release_url"
          target="_blank"
          rel="noopener noreferrer"
          class="mt-1 inline-flex items-center gap-0.5 text-[var(--text-primary)] hover:underline"
          >查看更新内容<ArrowUpRight :size="12"
        /></a>
      </div>
      <Button
        v-if="updates.label.value && !updates.downloading.value"
        variant="accent"
        size="sm"
        :disabled="!!updates.pending.value"
        @click="updates.primary"
        >{{ updates.label.value }}</Button
      >
    </div>
  </section>
</template>
