<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue';
import { Download } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ProgramProgress from '@/components/modals/ProgramProgress.vue';
import { programClient, running, type ProgramStatus } from '@/composables/usePrograms';
import { authFailure } from '@/lib/authForms';
import { ApiError } from '@/lib/errorMessages';
import { versionMessages } from '@/lib/versions';
import { useAuthStore } from '@/stores/auth';

const props = defineProps<{ id: string; name: string }>();
const emit = defineEmits<{ installed: []; installing: [active: boolean] }>();
const auth = useAuthStore();
const api = programClient(props.id);
const state = ref<ProgramStatus>();
const submitting = ref(false);
const error = ref('');
const refresh = ref(0);
const unavailable = ref(false);
const active = computed(() => running(state.value?.installation.stage));
const recommended = computed(() => state.value?.install && !state.value.install_reason);
const busy = computed(() => state.value?.busy || state.value?.automatic === 'checking');

// Lock only the provider while a download or its acknowledgement is pending.
const awaitingReceipt = ref(false);
watch(
  () =>
    !unavailable.value && (submitting.value || awaitingReceipt.value || active.value || busy.value),
  (value) => emit('installing', value),
  { flush: 'sync' },
);
onScopeDispose(() => emit('installing', false));

// A new card also picks up a server task started before a page reload.
watch(
  [() => auth.masked, refresh],
  ([masked], _, cleanup) => {
    if (masked) return;
    unavailable.value = false;
    let live = true;
    let delay = 1500;
    let timer: ReturnType<typeof setTimeout>;
    cleanup(() => {
      live = false;
      clearTimeout(timer);
    });
    async function read() {
      try {
        const next = await api.versions();
        if (!live) return;
        state.value = next;
        awaitingReceipt.value = false;
        if (!active.value && !busy.value) {
          if (next.readiness !== 'not_selected') emit('installed');
          return;
        }
        error.value = '';
        delay = 1500;
      } catch (cause) {
        if (!live) return;
        if (cause instanceof ApiError && [403, 404].includes(cause.status)) {
          unavailable.value = true;
          awaitingReceipt.value = false;
          return;
        }
        delay = Math.min(delay * 2, 15000);
        // Keep the last progress and only repeat the read, never the install.
      }
      timer = setTimeout(read, delay);
    }
    void read();
  },
  { immediate: true },
);

async function install() {
  if (submitting.value || auth.masked || busy.value || active.value) return;
  submitting.value = true;
  error.value = '';
  try {
    state.value = await api.apply('install', recommended.value ? {} : { channel: 'latest' });
  } catch (cause) {
    const { code } = authFailure(cause);
    error.value = versionMessages[code ?? ''] ?? '未检测到安装任务，请重试。';
    awaitingReceipt.value = true;
    state.value = undefined;
  } finally {
    submitting.value = false;
    refresh.value++;
  }
}
</script>

<template>
  <div class="mt-1.5 text-xs text-[var(--text-secondary)]">
    <p v-if="unavailable">暂时无法管理此程序</p>
    <ProgramProgress
      v-else-if="state && active"
      :job="state.installation"
      compact
      installing
      disabled
    />
    <template v-else-if="submitting || !state || busy || state.readiness !== 'not_selected'">
      <span role="status">{{ submitting ? '正在准备安装' : '正在检查安装状态' }}</span>
      <progress :aria-label="name + ' 安装进度'" class="mt-1 block h-1 w-full" />
    </template>
    <template v-else>
      <p class="mb-1.5 text-[var(--text-muted)]">未安装</p>
      <ProgramProgress
        v-if="state.installation.stage === 'failed'"
        :job="state.installation"
        :installing="false"
        :can-check-updates="false"
        disabled
      />
      <p v-else-if="error" role="alert">{{ error }}</p>
      <Button
        v-if="recommended || state.latest_install"
        size="sm"
        variant="outline"
        :aria-label="'一键安装 ' + name"
        :disabled="auth.masked"
        @click="install"
      >
        <Download :size="14" />一键安装
      </Button>
      <p v-else>当前暂无可用安装包</p>
      <p v-if="!recommended && state.latest_install" class="mt-1">
        官方最新版，可能尚未通过 Curio 验收
      </p>
    </template>
  </div>
</template>
