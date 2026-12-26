<script setup lang="ts">
import { useModelChoices } from '@/composables/useModelChoices';
import ModelPages from './ModelPages.vue';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  Check,
  Ellipsis,
  ChevronLeft,
  ChevronRight,
  Copy,
  GitBranchPlus,
  Info,
  RefreshCw,
} from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import Button from '@/components/ui/Button.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { searchHint } from '@/lib/attachmentHelpers';
import { harnessLabel } from '@/lib/harnessLabel';
import { historicalModel } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { copyToClipboard, formatDateTime } from '@/lib/utils';
import { useBranchStore, useSettingsStore } from '@/stores';
import { useWaitPhase } from '@/composables/useWaitPhase';
import type { AnswerIndex, MessageVersionDetail, ResponseVerbosity } from '@/types/api';
import ModelEffortPicker from './ModelEffortPicker.vue';
import VerbosityPicker from './VerbosityPicker.vue';

const props = defineProps<{
  branchId: string;
  questionId?: string;
  rawText: string;
  version: MessageVersionDetail | null;
  allVersions: AnswerIndex[];
  canBranch: boolean;
  canRegenerate: boolean;
}>();

const emit = defineEmits<{
  'create-branch': [event: MouseEvent];
  'switch-version': [versionId: string];
  regenerate: [
    payload: { model: string | null; effort: string | null; responseVerbosity: ResponseVerbosity },
  ];
}>();

const settingsStore = useSettingsStore();
const branchStore = useBranchStore();
const copied = ref(false);
const command = computed(() => branchStore.commands[props.branchId]);
const regenerating = computed(
  () => command.value?.kind === 'regenerate' && command.value.messageId === props.questionId,
);
let copyTimer: ReturnType<typeof setTimeout> | undefined;

async function handleCopy() {
  const success = await copyToClipboard(props.rawText).catch(() => false);
  if (!success) {
    pushToast('复制失败，请选中回答后手动复制', { variant: 'warning' });
    return;
  }
  copied.value = true;
  pushToast('已复制回答内容', { variant: 'success', durationMs: 1800 });
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => {
    copied.value = false;
  }, 1800);
}
onBeforeUnmount(() => clearTimeout(copyTimer));

// 仅本次重新生成使用的临时模型/档位/回答详略度（不修改全局设置，对齐 PRD §5.8 AC-24）
const regenModel = ref<string | null>(null);
const regenEffort = ref<string | null>(null);
const regenVerbosity = ref<ResponseVerbosity>('balanced');

const currentVersionPos = computed(() => {
  if (!props.version || props.allVersions.length === 0) return -1;
  return props.allVersions.findIndex((v) => v.id === props.version?.id);
});

const request = computed(() => {
  const state = branchStore.versionRequests[props.branchId];
  return state && props.allVersions.some((v) => v.id === state.id) ? state : undefined;
});
const versionPhase = useWaitPhase(() =>
  request.value?.failed ? undefined : request.value?.started,
);
const selectionPos = computed(() =>
  request.value && !request.value.failed
    ? props.allVersions.findIndex((v) => v.id === request.value?.id)
    : currentVersionPos.value,
);
const combo = computed(() => branchStore.combo(props.branchId));
const moreOpen = ref(false);
const page = ref<'更多操作' | '回答详情' | '重新回答'>('更多操作');
const panel = ref<HTMLElement>();
const modelRows = useModelChoices();
const models = computed(() => settingsStore.modelsFor(combo.value.harnessId));
const regenCap = computed(() => models.value.find((m) => m.id === regenModel.value));

watch(
  () => props.canRegenerate,
  (allowed) => {
    if (!allowed && page.value === '重新回答') moreOpen.value = false;
  },
);

async function navigate(to: typeof page.value) {
  page.value = to;
  if (to === '回答详情')
    void settingsStore.resolveModels(props.version?.harness_id, props.version?.model);
  if (to === '重新回答') {
    regenModel.value = null;
    regenEffort.value = combo.value.effort;
    regenVerbosity.value = settingsStore.globalSettings.response_verbosity;
    void settingsStore.syncNative(combo.value.harnessId);
  }
  await nextTick();
  panel.value?.querySelector<HTMLButtonElement>('button:enabled')?.focus({ preventScroll: true });
}

const regenSearchHint = computed(() =>
  searchHint(
    settingsStore.harness(combo.value.harnessId),
    regenCap.value,
    settingsStore.globalSettings.search_enabled,
  ),
);
const regenEffortMismatch = computed(() => {
  const cap = regenCap.value;
  if (!cap) return true;
  if (!cap.supports_effort) return regenEffort.value !== null;
  if (!regenEffort.value) return false;
  return !cap.efforts.some((e) => e.value === regenEffort.value);
});

function confirmRegeneration() {
  if (
    !moreOpen.value ||
    !props.canRegenerate ||
    command.value ||
    !regenCap.value?.available ||
    regenEffortMismatch.value
  )
    return;
  moreOpen.value = false;
  emit('regenerate', {
    model: regenCap.value.id,
    effort: regenEffort.value,
    responseVerbosity: regenVerbosity.value,
  });
}

function handleRegenModelChange(modelId: string) {
  const firstChoice = !regenModel.value;
  regenModel.value = modelId;
  if (firstChoice)
    void nextTick(() =>
      panel.value?.querySelector<HTMLElement>('[data-testid="model-picker-trigger"]')?.focus(),
    );
  const cap = regenCap.value;
  if (cap && !cap.supports_effort) {
    regenEffort.value = null;
  } else if (cap && regenEffort.value && !cap.efforts.some((e) => e.value === regenEffort.value)) {
    regenEffort.value = null;
  }
}

// 详情只解析本版本记录的值，不能用节点下次提问的组合代填。
const savedModel = computed(() =>
  settingsStore
    .harness(props.version?.harness_id)
    ?.models.find((m) => m.id === props.version?.model),
);

const savedEffortLabel = computed(() => {
  const cap = savedModel.value;
  const effort = props.version?.effort;
  if (cap && !cap.supports_effort) return '默认（不可调）';
  if (!effort) return '未知 / 默认';
  return cap?.efforts.find((e) => e.value === effort)?.label ?? effort;
});

const panelProps = {
  side: 'top',
  align: 'start',
  sideOffset: 6,
  collisionPadding: { top: 24, bottom: 12, left: 12, right: 12 },
  prioritizePosition: true,
  hideWhenDetached: true,
} as const;
</script>

<template>
  <!-- 抵消复制按钮内侧留白，让图标左缘与回答正文对齐。 -->
  <div
    data-testid="answer-actions"
    role="group"
    aria-label="回答快捷操作"
    class="-ml-2 flex w-fit max-w-full flex-wrap items-center gap-0.5 pt-2 text-[var(--text-secondary)]"
  >
    <Tooltip :text="copied ? '已复制' : '复制'" :disabled="!rawText">
      <Button
        variant="ghost"
        size="icon"
        aria-label="复制"
        :disabled="!rawText"
        @click="handleCopy"
      >
        <Check
          v-if="copied"
          aria-hidden="true"
          :size="17"
          :stroke-width="1.75"
          class="text-[var(--status-success)]"
        />
        <Copy v-else aria-hidden="true" :size="17" :stroke-width="1.75" />
      </Button>
    </Tooltip>

    <Tooltip v-if="canBranch" text="新建分支">
      <Button
        variant="ghost"
        size="icon"
        aria-label="新建分支"
        @click="emit('create-branch', $event)"
      >
        <GitBranchPlus aria-hidden="true" :size="17" :stroke-width="1.75" />
      </Button>
    </Tooltip>

    <PopoverRoot v-if="version" v-model:open="moreOpen" @update:open="page = '更多操作'">
      <Tooltip text="更多操作" :disabled="moreOpen">
        <PopoverTrigger as-child>
          <Button
            variant="ghost"
            size="icon"
            aria-label="更多操作"
            :aria-busy="regenerating"
            class="aria-expanded:bg-[var(--bg-subtle)]"
          >
            <RefreshCw
              v-if="regenerating"
              class="motion-safe:animate-spin"
              :size="17"
              aria-hidden="true"
            />
            <Ellipsis v-else aria-hidden="true" :size="18" />
          </Button>
        </PopoverTrigger>
      </Tooltip>
      <PopoverPortal>
        <PopoverContent
          v-bind="panelProps"
          :aria-label="page"
          class="curio-reka-popover z-50 max-w-[calc(100vw-1.5rem)] rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] shadow-[var(--shadow-popover)] transition-[width] duration-150 ease-[var(--ease-standard)]"
          :class="page === '更多操作' ? 'w-44 p-1.5' : 'w-80 p-3'"
          @escape-key-down="
            (event) => {
              if (page !== '更多操作') {
                event.preventDefault();
                navigate('更多操作');
              }
            }
          "
        >
          <div ref="panel">
            <template v-if="page === '更多操作'">
              <Button
                variant="ghost"
                class="w-full justify-start gap-2 rounded-[var(--radius-md)]"
                aria-label="详情"
                @click="navigate('回答详情')"
              >
                <Info :size="16" :stroke-width="1.75" aria-hidden="true" />详情
              </Button>
              <Button
                v-if="canRegenerate"
                variant="ghost"
                class="w-full justify-start gap-2 rounded-[var(--radius-md)]"
                aria-label="重新回答"
                :disabled="!!command"
                @click="navigate('重新回答')"
              >
                <RefreshCw :size="16" :stroke-width="1.75" aria-hidden="true" />重新回答
                <ChevronRight class="ml-auto" :size="15" :stroke-width="1.75" aria-hidden="true" />
              </Button>
            </template>
            <template v-else>
              <button
                type="button"
                class="mb-2 flex cursor-pointer items-center gap-1 rounded-[var(--radius-sm)] p-1 text-sm font-medium transition-colors hover:bg-[var(--bg-subtle)]"
                @click="navigate('更多操作')"
              >
                <ChevronLeft :size="16" :stroke-width="1.75" aria-hidden="true" />
                <span class="sr-only">返回更多操作，</span>{{ page }}
              </button>
              <dl
                v-if="page === '回答详情'"
                class="max-h-[65dvh] overflow-y-auto grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 leading-5 [overflow-wrap:anywhere] [&_dt]:text-[var(--text-secondary)]"
              >
                <dt>Harness</dt>
                <dd>{{ version.harness_id ? harnessLabel(version.harness_id) : '未知' }}</dd>
                <dt>模型</dt>
                <dd>
                  {{
                    version.model
                      ? (savedModel?.label ?? historicalModel(version.model))
                      : '未知 / 默认'
                  }}
                </dd>
                <dt>思考强度</dt>
                <dd>{{ savedEffortLabel }}</dd>
                <dt>联网搜索</dt>
                <dd>{{ version.search_enabled ? '已开启' : '已关闭' }}</dd>
                <dt>版本</dt>
                <dd>v{{ version.version_index }}</dd>
                <dt>生成时间</dt>
                <dd>{{ formatDateTime(version.created_at) }}</dd>
                <template v-if="version.anchors.length">
                  <dt>下级分支</dt>
                  <dd>{{ version.anchors.length }} 个</dd>
                </template>
              </dl>
              <template v-else-if="!regenModel">
                <p class="mb-1 px-2 text-[var(--text-secondary)]">请选择本次回答的模型</p>
                <div class="max-h-[min(18rem,55dvh)] overflow-y-auto overscroll-contain">
                  <p v-if="!models.length" role="status" class="p-2">暂无可用模型</p>
                  <ModelPages v-slot="{ visible }" :harness-id="combo.harnessId">
                    <button
                      v-for="model in modelRows(models.filter((row) => visible(row.id)), null)"
                      :key="model.id"
                      type="button"
                      :data-testid="`model-option-${model.id}`"
                      :title="model.label"
                      class="block w-full [overflow-wrap:anywhere] rounded-lg px-2 py-2.5 text-left text-sm hover:bg-[var(--bg-subtle)]"
                      :aria-expanded="model.expanded"
                      @click="model.toggle ? model.toggle() : handleRegenModelChange(model.id)"
                    >
                      {{ model.label }}
                      <small
                        v-if="model.connection_label"
                        class="block truncate text-[var(--text-muted)]"
                        >{{ model.connection_label }}</small
                      >
                    </button>
                  </ModelPages>
                </div>
              </template>
              <div v-else class="space-y-2.5">
                <ModelEffortPicker
                  :harness-id="combo.harnessId"
                  :model="regenModel"
                  :effort="regenEffort"
                  stacked
                  @update:model="handleRegenModelChange"
                  @update:effort="regenEffort = $event"
                />
                <p v-if="regenSearchHint" class="text-[var(--text-muted)]">{{ regenSearchHint }}</p>
                <div class="flex items-center justify-between gap-2">
                  <span class="font-medium text-[var(--text-secondary)]">回答篇幅</span>
                  <VerbosityPicker v-model="regenVerbosity" compact menu-side="top" align="right" />
                </div>
                <div class="flex justify-end gap-1.5 pt-1">
                  <Button variant="outline" size="xs" @click="moreOpen = false">取消</Button>
                  <Button
                    size="xs"
                    data-testid="confirm-custom-regenerate"
                    :disabled="!!command || !regenCap?.available || regenEffortMismatch"
                    @click="confirmRegeneration"
                    >确认重新回答</Button
                  >
                </div>
              </div>
            </template>
          </div>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>

    <div
      v-if="allVersions.length > 1 && currentVersionPos >= 0"
      role="group"
      aria-label="切换回答版本"
      class="inline-flex items-center text-xs tabular-nums"
    >
      <Button
        variant="ghost"
        size="icon"
        aria-label="上一版本"
        title="查看上一版本"
        :disabled="selectionPos <= 0"
        @click="emit('switch-version', allVersions[selectionPos - 1].id)"
      >
        <ChevronLeft aria-hidden="true" :size="15" :stroke-width="1.75" />
      </Button>
      <span
        :aria-busy="!!request && !request.failed"
        :class="{
          'motion-safe:animate-pulse': !!request && !request.failed && versionPhase !== 'immediate',
        }"
        >v{{ version?.version_index }} / {{ allVersions.length }}</span
      >
      <Button
        variant="ghost"
        size="icon"
        aria-label="下一版本"
        title="查看下一版本"
        :disabled="selectionPos >= allVersions.length - 1"
        @click="emit('switch-version', allVersions[selectionPos + 1].id)"
      >
        <ChevronRight aria-hidden="true" :size="15" :stroke-width="1.75" />
      </Button>
      <span
        v-if="request?.failed"
        class="inline-flex items-center gap-1 text-[var(--text-muted)]"
        role="status"
      >
        切换版本失败
        <button type="button" class="underline" @click="emit('switch-version', request.id)">
          重试
        </button>
      </span>
    </div>
  </div>
</template>
