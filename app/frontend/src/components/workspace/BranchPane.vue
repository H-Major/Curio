<script setup lang="ts">
import { useNavigation } from '@/composables/workspaceNavigation';
import OpeningFeedback from './OpeningFeedback.vue';
import { computed, ref, watch } from 'vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore } from '@/stores';
import type { AnchorInput, AnchorRecord, ResponseVerbosity } from '@/types/api';
import Composer from './Composer.vue';
import HistoricalBanner from './HistoricalBanner.vue';
import MessageList from './MessageList.vue';

const props = withDefaults(
  defineProps<{
    branchId: string;
    role: 'single' | 'parent' | 'current';
    loadError?: string | null;
  }>(),
  {
    loadError: null,
  },
);

const emit = defineEmits<{
  'jump-child': [branchId: string];
  'open-source': [branchId:string,versionId:string];
  'open-anchor-popover': [
    payload: {
      anchors: AnchorRecord[];
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  'branch-source': [
    payload: {
      branchId: string;
      anchor: AnchorInput;
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  reload: [branchId: string];

  'open-materials': [];
  'activate-pane': [];
}>();

const branchStore = useBranchStore();
const runs = useRunStore();
const composerRef = ref<InstanceType<typeof Composer> | null>(null);

const branch = computed(() => branchStore.branchesById[props.branchId] ?? null);
const navigation = useNavigation();
const started = ref(performance.now());
const readError = computed(
  () => branchStore.loadErrors[props.branchId] || (!branch.value && props.loadError) || '',
);
watch(
  () => props.branchId,
  (id) => {
    const target = navigation?.opening.value;
    started.value = target?.branchId === id ? target.started : performance.now();
  },
  { immediate: true },
);
function retryLoad() {
  started.value = performance.now();
  emit('reload', props.branchId);
}
const historicalView = computed(() => branchStore.historicalViewByBranch[props.branchId] ?? null);
const isHistorical = computed(() => Boolean(historicalView.value?.is_historical));
const isDualPane = computed(() => props.role !== 'single');
const paneRole = computed<'primary' | 'parent'>(() =>
  props.role === 'parent' ? 'parent' : 'primary',
);

async function handleSwitchVersion(versionId: string) {
  try {
    const branchId = props.branchId;
    await branchStore.openVersionView(versionId, undefined, {
      branchId,
      current: () => props.branchId === branchId,
    });
  } catch {
    // Keep the confirmed version visible. Retry is offered next to its arrows.
  }
}

async function handleRegenerate(payload: {
  messageId: string;
  answerVersionId: string;
  model: string | null;
  effort: string | null;
  responseVerbosity: ResponseVerbosity;
}) {
  try {
    await branchStore.regenerateTurn(props.branchId, payload.messageId, payload.answerVersionId, {
      model: payload.model,
      effort: payload.effort,
      responseVerbosity: payload.responseVerbosity,
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '重新回答失败', { variant: 'danger' });
  }
}

async function handleRetryRun(runId: string) {
  try {
    await branchStore.retryRun(props.branchId, runId);
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '重新发送失败', { variant: 'danger' });
  }
}

function handleBranchSource(payload: {
  anchor: AnchorInput;
  rect: { top: number; left: number; width: number; height: number };
}) {
  emit('branch-source', {
    branchId: props.branchId,
    anchor: payload.anchor,
    rect: payload.rect,
  });
}

defineExpose({
  focusComposer: () => composerRef.value?.focus(),
});
</script>

<template>
  <section
    class="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
    :class="role === 'parent' ? 'bg-[var(--bg-sidebar)]/35' : 'bg-[var(--bg-canvas)]'"
    :aria-label="
      role === 'parent'
        ? '上级对话面板'
        : role === 'current'
          ? '当前对话面板'
          : '当前对话工作区'
    "
    data-attachment-pane
    :data-testid="`branch-pane-${role}`"
    :data-branch-id="branchId"
  >
    <!-- 历史只读版本提示条 -->
    <HistoricalBanner
      v-if="isHistorical && historicalView"
      :version-index="historicalView.version.version_index"
      @return-current="branchStore.exitHistoricalView(branchId)"
    />

    <OpeningFeedback v-if="!branch" :started="started" :error="readError" @retry="retryLoad" />

    <div
      v-if="branch && readError && !runs.syncFailures[branchId] && !branchStore.commands[branchId]"
      class="flex items-center justify-center gap-2 px-4 py-1 text-xs text-[var(--text-secondary)]"
      role="status"
    >
      <span class="truncate">刷新对话失败，{{ readError }}</span>
      <button type="button" class="shrink-0 underline" @click="retryLoad">重试</button>
    </div>

    <!-- 对话流与悬浮于对话内容之上的输入区 -->
    <MessageList
      v-if="branch"
      v-slot="{ onSubmitting }"
      :branch="branch"
      :historical-view="historicalView"
      :compact="isDualPane"
      :pane-role="paneRole"
      @finish-editing="composerRef?.finishEditing()"
      @jump-child="emit('jump-child', $event)"
      @open-source="(id,version) => emit('open-source',id,version)"
      @open-anchor-popover="emit('open-anchor-popover', $event)"
      @branch-source="handleBranchSource"
      @switch-version="handleSwitchVersion"
      @regenerate="handleRegenerate"
      @retry="handleRetryRun"
    >
      <!-- 历史只读态隐藏输入框，返回当前路径自动恢复草稿 -->
      <Composer
        v-if="!isHistorical"
        ref="composerRef"
        :branch-id="branchId"
        :compact="isDualPane"
        :pane-role="paneRole"
        @submitting="onSubmitting"
        @open-materials="emit('open-materials')"
        @activate-pane="emit('activate-pane')"
      />
    </MessageList>
  </section>
</template>
