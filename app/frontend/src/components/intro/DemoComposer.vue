<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { ArrowUp, FolderCode, Mic, Square, X } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ComposerOptionsMenu from '@/components/workspace/ComposerOptionsMenu.vue';
import ComposerOptionsPanel from '@/components/workspace/ComposerOptionsPanel.vue';
import ComposerTools from '@/components/workspace/ComposerTools.vue';
import VoiceInputStatus from '@/components/workspace/VoiceInputStatus.vue';
import type { ResponseVerbosity } from '@/types/api';
import { demoHarness, demoHarnesses, harnessForModel } from './harnesses';

const props = withDefaults(
  defineProps<{
    mobile: boolean;
    prompt?: string;
    shortcut?: string;
    showModel: boolean;
    previousHarness?: string;
    contextRemaining: number;
    materialsCount?: number;
    voiceEnabled?: boolean;
    workDir?: string;
    nextPrompt?: string;
  }>(),
  {
    prompt: undefined,
    shortcut: undefined,
    previousHarness: undefined,
    materialsCount: undefined,
    voiceEnabled: true,
    workDir: undefined,
    nextPrompt: undefined,
  },
);
const emit = defineEmits<{
  action: [];
  send: [];
  openMaterials: [];
  openFiles: [];
}>();
const model = defineModel<string>('model', { required: true });
const effort = defineModel<string | null>('effort', { required: true });
const verbosity = defineModel<ResponseVerbosity>('verbosity', { required: true });
const harness = computed(() => harnessForModel(model.value));
const current = computed(() => harness.value.models.find((m) => m.id === model.value)!);
const willSwitchHarness = computed(
  () => !!props.previousHarness && props.previousHarness !== harness.value.icon_key,
);

const toolsOpen = ref(false);
const toolOptions = ref<InstanceType<typeof ComposerOptionsPanel>>();

const recording = ref(false);
const voiceSeconds = ref(0);
const voiceTranscript = ref('');
const voiceLevels = [
  0.22, 0.36, 0.62, 0.45, 0.78, 0.55, 0.34, 0.72, 0.88, 0.5, 0.4, 0.66,
  0.84, 0.52, 0.38, 0.74, 0.6, 0.42, 0.8, 0.48, 0.35, 0.65, 0.44, 0.28,
];
let voiceTick: ReturnType<typeof setInterval> | undefined;
let voiceDone: ReturnType<typeof setTimeout> | undefined;

function stopVoiceTimers() {
  clearInterval(voiceTick);
  clearTimeout(voiceDone);
  voiceTick = undefined;
  voiceDone = undefined;
}

function startVoice() {
  if (recording.value) return finishVoice();
  const sample = props.nextPrompt ?? '按回车也要等吗？';
  recording.value = true;
  voiceSeconds.value = 1;
  voiceTranscript.value = sample.slice(0, Math.max(4, Math.ceil(sample.length / 2)));
  stopVoiceTimers();
  voiceTick = setInterval(() => {
    voiceSeconds.value += 1;
    voiceTranscript.value = sample;
  }, 700);
  voiceDone = setTimeout(finishVoice, 1500);
}

function cancelVoice() {
  stopVoiceTimers();
  recording.value = false;
  voiceTranscript.value = '';
}

function finishVoice() {
  stopVoiceTimers();
  if (!recording.value) return;
  recording.value = false;
  voiceTranscript.value = '';
  if (!props.prompt) emit('action');
}

onBeforeUnmount(stopVoiceTimers);
defineExpose({ startVoice });

function changeHarness(id: string) {
  if (id === harness.value.icon_key) return;
  model.value = demoHarness(id).models[0].id;
  effort.value = null;
}

function changeModel(id: string) {
  const next = harness.value.models.find((m) => m.id === id);
  if (!next) return;
  if (!next.efforts.some((level) => level.value === effort.value)) effort.value = null;
  model.value = id;
}

const optionProps = computed(() => ({
  mobile: props.mobile,
  initialized: true,
  canChangeHarness: true,
  disabled: false,
  saving: false,
  harnessId: harness.value.icon_key,
  harnessIds: demoHarnesses.map((item) => item.icon_key),
  harnessLabel: (id: string) => demoHarness(id).display_name,
  harnessIconKey: (id: string) => demoHarness(id).icon_key,
  models: harness.value.models,
  model: model.value,
  effort: effort.value,
  verbosity: verbosity.value,
}));
</script>

<template>
  <div class="mx-auto w-full max-w-[var(--reading-max-width)]">
    <button
      v-if="workDir"
      type="button"
      title="打开开发工具"
      class="mb-1.5 flex max-w-full cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
      @click="emit('openFiles')"
    >
      <FolderCode :size="15" class="shrink-0" aria-hidden="true" />
      <span class="truncate">{{ workDir }}</span>
    </button>

    <div class="composer-surface" :class="mobile ? 'is-mobile' : 'is-desktop'">
      <p
        v-if="recording && voiceTranscript"
        class="px-2 pt-1 pb-2 text-sm text-[var(--text-secondary)]"
        aria-live="polite"
      >
        {{ voiceTranscript }}
      </p>
      <p
        v-else-if="willSwitchHarness"
        class="px-2 pt-1 pb-2 text-xs text-[var(--accent-primary)]"
        role="status"
      >
        发送时将自动新建分支并切换至 {{ harness.display_name }}
      </p>
      <p
        v-else-if="showModel"
        class="px-2 pt-1 pb-2 text-xs text-[var(--text-secondary)]"
        role="status"
      >
        {{ harness.display_name }} · {{ model }}
      </p>

      <div class="flex flex-wrap items-center gap-2">
        <Button
          v-if="recording"
          variant="ghost"
          size="icon"
          class="size-9 rounded-full text-[var(--text-primary)]"
          aria-label="取消录音"
          title="取消录音"
          @click="cancelVoice"
        >
          <X :size="22" :stroke-width="1.9" aria-hidden="true" />
        </Button>
        <ComposerTools
          v-else
          v-model:open="toolsOpen"
          :label="mobile ? undefined : '文件、用量与提问选项'"
          disabled
          attach-hint="预览不支持上传附件"
          :materials-count="materialsCount"
          @escape="toolOptions?.escape($event)"
          @open-materials="emit('openMaterials')"
        >
          <template #context>
            <span
              class="inline-flex items-center gap-2 tabular-nums"
              :title="`模型上下文窗口 ${current.contextWindow} tokens，示例剩余容量 ${contextRemaining}%`"
            >
              <span
                class="ring-meter"
                role="progressbar"
                aria-label="上下文窗口剩余容量"
                :aria-valuenow="contextRemaining"
                :style="{ '--remaining': contextRemaining + '%' }"
              />
              {{ current.contextWindow }} · 剩余
              <span class="font-medium text-[var(--status-success)]">{{ contextRemaining }}%</span>
            </span>
          </template>
          <template #quota>
            <span class="inline-flex items-center gap-2 tabular-nums">
              示例
              <span class="font-medium text-[var(--status-success)]">{{ harness.quota }}%</span>
            </span>
          </template>
          <ComposerOptionsPanel
            v-if="!mobile"
            ref="toolOptions"
            inline
            v-bind="optionProps"
            @update:harness-id="changeHarness"
            @update:model="changeModel"
            @update:effort="effort = $event"
            @update:verbosity="verbosity = $event"
          />
        </ComposerTools>

        <VoiceInputStatus
          v-if="recording"
          class="min-w-0 flex-1"
          phase="recording"
          :seconds="voiceSeconds"
          :levels="voiceLevels"
          :slipping="false"
        />
        <p v-else-if="prompt" class="prompt flex-1">{{ prompt }}</p>
        <button
          v-else
          class="flex-1 cursor-pointer truncate text-left text-[var(--text-muted)]"
          :class="{ 'text-sm': shortcut }"
          :aria-label="shortcut ?? '填入示例追问'"
          @click="emit('action')"
        >
          {{ shortcut ?? '输入你的问题…' }}
        </button>

        <div class="ml-auto flex min-w-0 items-center gap-1.5">
          <ComposerOptionsMenu
            v-if="!recording"
            v-bind="optionProps"
            @update:harness-id="changeHarness"
            @update:model="changeModel"
            @update:effort="effort = $event"
            @update:verbosity="verbosity = $event"
          />
          <Button
            v-if="voiceEnabled"
            :variant="recording ? 'default' : 'ghost'"
            size="icon"
            class="size-9 rounded-full"
            :aria-label="recording ? '完成语音输入' : '体验语音输入'"
            :title="recording ? '完成语音输入' : '本地语音输入（预览模拟）'"
            @click="startVoice"
          >
            <Square v-if="recording" :size="14" fill="currentColor" aria-hidden="true" />
            <Mic v-else :size="19" aria-hidden="true" />
          </Button>
          <Button
            v-if="prompt && !recording"
            size="icon"
            class="size-9 rounded-full"
            aria-label="发送示例问题"
            @click="emit('send')"
          >
            <ArrowUp :size="20" :stroke-width="2.5" aria-hidden="true" />
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.composer-surface {
  container-type: inline-size;
  font-size: var(--composer-font-size);
}

/* 预览模式按所选设备而非宿主页宽度决定 Harness 按钮形态。 */
.is-mobile :deep(.harness-trigger) {
  background: transparent;
  padding-inline: 0.5rem;
}

.is-mobile :deep(.harness-trigger[aria-expanded='true']) {
  background: transparent;
  color: var(--accent-primary);
}

.is-mobile :deep(.harness-trigger > span) {
  display: none;
}

.is-desktop :deep(.harness-trigger) {
  background: var(--bg-subtle);
}

.is-desktop :deep(.harness-trigger:hover) {
  background: var(--border-default);
  color: var(--text-primary);
}

.is-desktop :deep(.harness-trigger > span) {
  display: inline;
}

.ring-meter {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  background: conic-gradient(var(--status-success) var(--remaining), var(--border-default) 0);
  mask: radial-gradient(closest-side, transparent 68%, black 75%);
}

@container (width < 28rem) {
  .prompt {
    order: -1;
    flex-basis: 100%;
    padding: 0.25rem 0.5rem 0;
  }
}
</style>
