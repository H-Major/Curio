<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import HarnessSection from '@/components/settings/HarnessSection.vue';
import Button from '@/components/ui/Button.vue';
import { localClient } from '@/composables/useConnectionSettings';
import { manageAntigravity, useSettingsStore } from '@/stores/settings';
import type { AntigravityCommand, AntigravityState } from '@/types/antigravity';
import ProgramCard from './ProgramCard.vue';
import Connections from './Connections.vue';
import ModelCatalog from '@/components/settings/connections/ModelCatalog.vue';

const emit = defineEmits<{ navigate: [section: 'connection' | 'models'] }>();
const settings = useSettingsStore();
const local = localClient();
const state = ref<AntigravityState>();
const path = ref('');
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
const available = computed(() => settings.harness('antigravity')?.models ?? []);
const paused = computed(() => !!state.value?.paused_models && !available.value.length);
let timer: ReturnType<typeof setTimeout> | undefined;
let revision = 0;

function schedule() {
  clearTimeout(timer);
  if (active.value && (pending.value || installing.value)) {
    timer = setTimeout(() => void run({ action: 'status' }, true), installing.value ? 450 : 2500);
  }
}

async function run(cmd: AntigravityCommand, quiet = false) {
  if (!active.value || action.value) return false;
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
onMounted(enter);
onActivated(enter);
onDeactivated(leave);
onBeforeUnmount(leave);
</script>

<template>
  <div
    class="text-xs leading-relaxed text-[var(--text-secondary)]"
    data-testid="antigravity-settings"
  >
    <HarnessSection name="connection">
      <template #actions>
        <Button
          variant="outline"
          size="xs"
          :disabled="busy || installing || pending || paused"
          @click="run({ action: 'check' })"
        >
          <RefreshCw :size="13" :class="{ 'animate-spin': action === 'check' }" />重新检测
        </Button>
      </template>
      <p v-if="!local">此处的「本机」指运行 CurioTree 的电脑，程序路径和导入的配置都来自该电脑。</p>
      <p v-if="error && !state?.program" role="alert" class="text-[var(--status-danger)]">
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
      <template v-if="state">
        <ProgramCard
          v-model:path="path"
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
    </HarnessSection>
    <HarnessSection v-if="state" name="models" :waiting="action === 'status'">
      <ModelCatalog
        :models="paused ? (state.paused_models ?? []) : available"
        :paused="paused"
        :reader="!!state?.reader_ready"
        :busy="busy || installing || pending"
        @connect="emit('navigate', 'connection')"
        @refresh="run({ action: 'status' })"
      />
    </HarnessSection>
  </div>
</template>
