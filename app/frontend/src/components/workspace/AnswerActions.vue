<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import {
  Check,
  ChevronDown,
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
const defaults = computed(() => ({
  model: combo.value.model,
  effort: combo.value.effort,
  responseVerbosity: settingsStore.globalSettings.response_verbosity,
}));
const regenCap = computed(() =>
  settingsStore.modelsFor(combo.value.harnessId).find((m) => m.id === regenModel.value),
);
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
  if (!cap.supports_effort) return false;
  if (!regenEffort.value) return true;
  return !cap.efforts.some((e) => e.value === regenEffort.value);
});

function initRegenPickerDefaults(open: boolean) {
  if (!open) return;
  regenModel.value = defaults.value.model;
  regenEffort.value = defaults.value.effort;
  regenVerbosity.value = defaults.value.responseVerbosity;
}

function handleRegenModelChange(modelId: string) {
  regenModel.value = modelId;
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
  class:
    'z-50 w-80 max-w-[calc(100vw-1.5rem)] rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 text-xs text-[var(--text-primary)] shadow-[var(--shadow-popover)]',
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

    <PopoverRoot v-if="version" v-slot="{ open }">
      <Tooltip text="详情" :disabled="open">
        <PopoverTrigger as-child>
          <Button
            variant="ghost"
            size="icon"
            aria-label="详情"
            class="aria-expanded:bg-[var(--bg-subtle)]"
          >
            <Info aria-hidden="true" :size="17" :stroke-width="1.75" />
          </Button>
        </PopoverTrigger>
      </Tooltip>
      <PopoverPortal>
        <PopoverContent
          v-bind="panelProps"
          class="max-h-[calc(100dvh-3rem)] overflow-y-auto"
          aria-label="回答详情"
        >
          <dl
            class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 leading-5 [overflow-wrap:anywhere] [&_dt]:text-[var(--text-secondary)]"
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
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>

    <div v-if="version && canRegenerate" class="inline-flex items-center">
      <Tooltip text="重新回答">
        <Button
          variant="ghost"
          size="icon"
          :aria-label="regenerating ? '正在重新回答' : '重新回答'"
          :disabled="!!command"
          :aria-busy="regenerating"
          data-testid="regenerate-button"
          @click="emit('regenerate', defaults)"
        >
          <RefreshCw
            aria-hidden="true"
            :size="17"
            :stroke-width="1.75"
            :class="{ 'motion-safe:animate-spin': regenerating }"
          />
        </Button>
      </Tooltip>

      <PopoverRoot v-slot="{ open, close }" @update:open="initRegenPickerDefaults">
        <Tooltip text="换个模型重新回答" :disabled="open">
          <PopoverTrigger as-child>
            <Button
              variant="ghost"
              size="icon"
              class="aria-expanded:bg-[var(--bg-subtle)]"
              :disabled="!!command"
              aria-label="换个模型重新回答"
            >
              <ChevronDown aria-hidden="true" :size="13" :stroke-width="1.75" />
            </Button>
          </PopoverTrigger>
        </Tooltip>
        <PopoverPortal>
          <PopoverContent v-bind="panelProps" class="space-y-2.5" aria-label="换个模型重新回答">
            <div>
              <p class="font-semibold">换个模型重新回答</p>
              <p class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                只对这一次生效，不会修改全局默认模型。
              </p>
            </div>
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
              <Button variant="outline" size="xs" @click="close()">取消</Button>
              <Button
                size="xs"
                data-testid="confirm-custom-regenerate"
                :disabled="regenEffortMismatch"
                @click="
                  emit('regenerate', {
                    model: regenModel,
                    effort: regenEffort,
                    responseVerbosity: regenVerbosity,
                  });
                  close();
                "
                >重新回答</Button
              >
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
    </div>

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
        :class="{ 'motion-safe:animate-pulse': !!request && !request.failed && versionPhase !== 'immediate' }"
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
