<script setup lang="ts">
import { computed, inject, onMounted, onUnmounted, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import { updatesKey } from '@/composables/useClientUpdates';
import { formatAppVersion, APP_VERSION } from '@/lib/appVersion';
import type { useRelayUpgrade } from './upgrade';

const props = defineProps<{ upgrade: ReturnType<typeof useRelayUpgrade> }>();
const { request, local } = props.upgrade;
const { state, target, percent, pending, warning, check, primary, notice } = inject(updatesKey)!;
const dialog = ref<HTMLDialogElement>();
const started = ref(false);
const timedOut = ref(false);
let timer: number | undefined;
const ready = computed(() => state.value?.phase === 'ready');
const downloading = computed(() => state.value?.phase === 'downloading');
const busy = computed(
  () => !timedOut.value && (started.value || state.value?.checking || pending.value === '/check'),
);
const problem = computed(() =>
  timedOut.value
    ? '检查更新超时，请稍后重试。'
    : warning.value ||
      state.value?.check_error?.message ||
      (!state.value ? '暂时无法检查更新。' : ''),
);
const actionable = computed(
  () =>
    ready.value ||
    downloading.value ||
    (!busy.value && !problem.value && state.value?.actions.includes('download')),
);
const title = computed(() =>
  downloading.value
    ? '正在下载更新'
    : ready.value
      ? '请安装更新后重试'
      : busy.value
        ? '正在检查更新…'
        : actionable.value
          ? '请更新 Curio 后重试'
          : '暂时无法连接中转站',
);

const action = computed(() => {
  if (downloading.value) return '确定';
  if (ready.value) return '安装更新';
  if (!actionable.value) return '重新检查';
  return state.value?.phase === 'paused' ? '继续下载' : '下载更新';
});

async function inspect() {
  const retry = timedOut.value;
  timedOut.value = false;
  started.value = true;
  clearTimeout(timer);
  timer = window.setTimeout(() => (timedOut.value = true), 15000);
  if (retry || !state.value?.checking) await check();
  if (!state.value?.checking) timedOut.value = false;
  started.value = false;
}
watch(busy, (value) => {
  if (!value) clearTimeout(timer);
});
watch(
  () => state.value?.checking,
  (checking) => {
    if (!checking) timedOut.value = false;
  },
);
onMounted(() => {
  if (!ready.value && !downloading.value) void inspect();
  dialog.value?.showModal();
});
onUnmounted(() => clearTimeout(timer));

function dismiss(cancel = false) {
  if (cancel) request.value?.cancel?.();
  if (ready.value) notice.value = false;
  request.value = undefined;
}
function proceed() {
  if (!actionable.value) return inspect();
  local();
  dismiss();
  if (!downloading.value) primary();
}
</script>
<template>
  <Teleport to="body">
    <dialog
      v-if="request"
      ref="dialog"
      aria-labelledby="relay-upgrade-title"
      class="m-auto w-[calc(100%-2rem)] max-w-md rounded-xl bg-[var(--bg-surface)] p-5 text-sm text-[var(--text-primary)] shadow-lg backdrop:bg-black/30"
      @keydown.stop
      @cancel.prevent="dismiss(!downloading && !ready)"
    >
      <h2 id="relay-upgrade-title" class="mb-3 text-base font-semibold" role="status">
        {{ title }}
      </h2>
      <p>
        {{
          request.incompatible
            ? '当前客户端与远程连接协议不兼容，请升级本机 Curio。'
            : '本机版本低于中转站，可能导致远程连接失败。'
        }}
      </p>
      <p class="my-2 text-xs text-[var(--text-secondary)]">
        本机 {{ APP_VERSION }} · 中转站 {{ formatAppVersion(request.relay)
        }}<template v-if="target && actionable"> · 可更新至 v{{ target.version }}</template>
      </p>
      <div v-if="downloading" class="flex items-center gap-3">
        <progress class="min-w-0 flex-1" :value="percent" max="100" aria-label="更新下载进度" />{{
          percent
        }}%
      </div>
      <p v-else-if="ready">更新已下载，安装并重启后将尝试恢复远程标签。</p>
      <p v-else-if="!busy && !actionable">
        {{ problem || '暂未发现适用于此设备的更新，请稍后再试。' }}
      </p>
      <p v-else-if="state?.error">{{ state.error.message }}</p>
      <div class="mt-5 flex flex-wrap justify-end gap-2">
        <Button v-if="!downloading" variant="outline" size="sm" @click="dismiss(!ready)">{{
          ready ? '稍后' : '取消'
        }}</Button>
        <Button
          v-if="!busy || downloading || ready"
          size="sm"
          variant="accent"
          :disabled="!downloading && !!pending"
          @click="proceed"
          >{{ action }}</Button
        >
      </div>
    </dialog>
  </Teleport>
</template>
