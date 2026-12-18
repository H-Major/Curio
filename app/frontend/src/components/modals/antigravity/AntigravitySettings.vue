<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { localClient } from '@/composables/useConnectionSettings';
import { manageAntigravity, useSettingsStore } from '@/stores/settings';
import type { AntigravityCommand, AntigravityState } from '@/types/antigravity';
import ProgramCard from './ProgramCard.vue';
import Connections from './Connections.vue';
import ModelCatalog from './ModelCatalog.vue';

type Page = 'connection' | 'models';
const props = defineProps<{ page: Page }>();
const emit = defineEmits<{ navigate: [page: Page] }>();
const settings = useSettingsStore();
const local = localClient();
const state = ref<AntigravityState>();
const action = ref('');
const error = ref('');
const active = ref(false);
const installing = computed(() => {
  const stage = state.value?.versions.installation.stage;
  return !!stage && !['idle', 'failed', 'cancelled', 'completed'].includes(stage);
});
const pending = computed(() => state.value?.login.state === 'pending');
const busy = computed(() => !!action.value || settings.isSavingSettings);
const ready = computed(() => !!state.value?.program && !state.value.error);
const models = computed(() => settings.harness('antigravity')?.models ?? []);
let timer: ReturnType<typeof setTimeout> | undefined;
let revision = 0;

function schedule() {
  clearTimeout(timer);
  if (active.value && (pending.value || installing.value)) {
    timer = setTimeout(() => void run({ action: 'status' }, true), installing.value ? 450 : 2500);
  }
}

async function run(cmd: AntigravityCommand, quiet = false) {
  if (!local || !active.value || action.value) return false;
  const ticket = ++revision;
  const initial = !state.value;
  const started = installing.value;
  clearTimeout(timer);
  if (!quiet) {
    action.value = cmd.action;
    error.value = '';
  }
  try {
    const result = await manageAntigravity(cmd);
    if (revision !== ticket) return false;
    state.value = result;
    if (initial || cmd.action !== 'status' || (started && !installing.value)) {
      await settings.refreshCapabilities();
    }
    return true;
  } catch (err) {
    if (revision === ticket)
      error.value = err instanceof Error ? err.message : '连接操作失败，请重试。';
    return false;
  } finally {
    if (revision === ticket) {
      action.value = '';
      schedule();
    }
  }
}
function enter() {
  if (active.value) return;
  active.value = true;
  void run({ action: 'status' });
}
function leave() {
  active.value = false;
  clearTimeout(timer);
  revision++;
  action.value = '';
  state.value = undefined;
  error.value = '';
}
watch(
  () => props.page,
  () => {
    error.value = '';
  },
);
onMounted(enter);
onActivated(enter);
onDeactivated(leave);
onBeforeUnmount(leave);
</script>

<template>
  <div
    class="space-y-4 text-xs leading-relaxed text-[var(--text-secondary)]"
    data-testid="antigravity-settings"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">
        Antigravity · {{ page === 'connection' ? '连接' : '模型' }}
      </h3>
      <Button
        v-if="local"
        variant="outline"
        size="xs"
        :disabled="busy || installing || pending"
        @click="run({ action: 'check' })"
      >
        <RefreshCw :size="13" :class="{ 'animate-spin': action === 'check' }" />重新检测
      </Button>
    </div>
    <p v-if="!local">
      请在运行 CurioTree 的电脑上管理
      Antigravity。局域网设备可使用已启用、且受系统沙箱保护的连接，可能消耗账号额度或产生 Gemini API
      费用。
    </p>
    <p
      v-if="error && (page !== 'connection' || !state?.program)"
      role="alert"
      class="text-[var(--status-danger)]"
    >
      {{ error }}
    </p>
    <p v-if="action" role="status">
      {{
        action === 'status'
          ? '正在读取程序信息…'
          : action === 'check' || action === 'program'
            ? '正在检测程序和模型…'
            : '正在处理，请稍候…'
      }}
    </p>
    <template v-if="page === 'connection' && state">
      <ProgramCard
        :state="state"
        :busy="busy || pending"
        :installing="installing"
        @run="run($event)"
      />
      <Connections
        :state="state"
        :ready="ready"
        :busy="busy || installing"
        :submit="run"
        @models="emit('navigate', 'models')"
      />
      <p v-if="error && state.program" role="alert" class="text-[var(--status-danger)]">
        {{ error }}
      </p>
    </template>
    <ModelCatalog
      v-else-if="page === 'models' && (state || !local)"
      :models="models"
      :local="local"
      :reader="!!state?.reader_ready"
      :busy="busy || installing || pending"
      @connect="emit('navigate', 'connection')"
      @refresh="run({ action: 'status' })"
    />
  </div>
</template>
