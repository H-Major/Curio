<script setup lang="ts">
import { computed, ref, watch, type UnwrapNestedRefs } from 'vue';
import { LoaderCircle, MessageSquareText, Mic, Square, X } from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import Button from '@/components/ui/Button.vue';
import { useSendShortcut } from '@/composables/useSendShortcut';
import type { useVoiceInput } from '@/composables/useVoiceInput';
import { generateClipboardImageName } from '@/engine/attachmentRules';
import ComposerLayout from './ComposerLayout.vue';
import ComposerSendButton from './ComposerSendButton.vue';
import type { PathItem, PathSpan } from '@/lib/pathSpans';
import ComposerWriting from './ComposerWriting.vue';
import VoiceInputStatus from './VoiceInputStatus.vue';

defineOptions({ inheritAttrs: false });
const draft = defineModel<string>({ required: true });
const composing = defineModel<boolean>('composing', { required: true });
const props = defineProps<{
  scope?: string;
  spans?: PathSpan[];
  voice: UnwrapNestedRefs<ReturnType<typeof useVoiceInput>>;
  label?: string;
  disabled: boolean;
  readonly?: boolean;
  loading?: boolean;
  filesDisabled: boolean;
  accept?: string;
  dropId: string;
  quotes: readonly { text: string; note?: string }[];
  hasChips: boolean;
  stop?: { disabled: boolean; busy: boolean; label?: string };
  send?: { label: string; title?: string; disabled: boolean; busy: boolean };
}>();
const emit = defineEmits<{
  edit: [value: string, spans: PathSpan[]];
  files: [files: File[]];
  removeQuote: [index: number];
  send: [];
  stop: [];
}>();
const box = ref<HTMLElement>();
const fileInputRef = ref<HTMLInputElement>();
const textareaRef = ref<InstanceType<typeof ComposerWriting>>();
const handleTextareaKeydown = useSendShortcut(() => emit('send'));
defineExpose({
  box,
  el: computed(() => textareaRef.value?.el),
  focus: () => textareaRef.value?.focus(),
  remember: () => textareaRef.value?.remember(),
  insert: (item: PathItem) => textareaRef.value?.insert(item),
  pickFiles: () => fileInputRef.value?.click(),
});

const voicePreview = ref<HTMLElement>();
const voiceLabel = computed(() => {
  if (props.voice.phase === 'starting') return '正在打开麦克风';
  if (props.voice.phase === 'finishing') return '正在识别';
  return props.voice.active ? '完成录音' : '开始语音输入';
});
watch(
  () => props.voice.transcript,
  () => {
    if (voicePreview.value) voicePreview.value.scrollTop = voicePreview.value.scrollHeight;
  },
  { flush: 'post' },
);

function handleFileInputChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  input.value = '';
  if (files.length) emit('files', files);
}

function handlePaste(event: ClipboardEvent) {
  const data = event.clipboardData;
  if (props.filesDisabled || !data) return;
  const files = data.files?.length
    ? Array.from(data.files)
    : Array.from(data.items ?? []).flatMap((item) => {
        const file = item.kind === 'file' && item.getAsFile();
        return file ? [file] : [];
      });
  if (!files.length) return;
  event.preventDefault();
  emit(
    'files',
    files.map((file) => {
      if (file.name && file.name !== 'image.png') return file;
      const type = file.type || 'image/png';
      return new File([file], generateClipboardImageName(type), { type });
    }),
  );
}
</script>

<template>
  <p
    v-if="voice.holding && voice.phase === 'recording'"
    role="status"
    class="select-none pb-2 text-center text-[13px] text-[var(--text-secondary)]"
  >
    <span v-if="voice.release === 'cancel'" class="font-semibold text-[var(--status-danger)]"
      >松开取消</span
    >
    <span v-else-if="voice.release === 'send'" class="font-semibold text-[var(--text-primary)]"
      >松开发送</span
    >
    <template v-else>松手填入 · ↑ 取消 · → 发送</template>
  </p>
  <slot name="above" />
  <AttachmentDropZone
    :disabled="filesDisabled"
    :test-id="dropId"
    class="rounded-[var(--composer-radius)]"
    @files-dropped="emit('files', $event)"
  >
    <div
      ref="box"
      data-testid="composer-box"
      class="composer-box composer-surface @container pointer-events-auto relative"
      v-bind="$attrs"
      @paste="handlePaste"
    >
      <slot name="before" />
      <!-- 隐藏的多文件选择器（按服务端开放后缀动态生成 accept） -->
      <input
        ref="fileInputRef"
        type="file"
        multiple
        :accept="accept || undefined"
        class="hidden"
        data-testid="composer-file-input"
        @change="handleFileInputChange"
      />

      <div
        class="flex max-h-[18dvh] flex-wrap gap-1.5 overflow-y-auto"
        :class="{ 'mb-1.5 px-1 pt-1': quotes.length || hasChips }"
      >
        <div
          v-for="(quote, index) in quotes"
          :key="index"
          data-testid="draft-quote"
          class="draft-chip"
          :title="[quote.text, quote.note].filter(Boolean).join('\n\n')"
        >
          <MessageSquareText
            :size="14"
            class="shrink-0 text-[var(--text-muted)]"
            aria-hidden="true"
          />
          <span class="truncate">{{ quote.text }}</span>
          <button
            type="button"
            class="draft-remove grid size-5 shrink-0 cursor-pointer place-items-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
            :aria-label="`移除引用 ${index + 1}`"
            :disabled="disabled || readonly"
            @click="emit('removeQuote', index)"
          >
            <X :size="14" />
          </button>
        </div>
        <slot name="chips" />
      </div>

      <div v-if="voice.active" data-voice-active class="flex items-start gap-2">
        <p
          v-if="voice.transcript"
          ref="voicePreview"
          class="max-h-24 min-w-0 flex-1 overflow-auto whitespace-pre-wrap break-words px-2 py-1 text-sm text-[var(--text-secondary)]"
          aria-live="polite"
        >
          {{ voice.transcript }}
        </p>
        <Button
          v-if="stop"
          data-testid="composer-stop-button"
          variant="ghost"
          size="xs"
          class="ml-auto"
          :disabled="stop.disabled"
          :aria-busy="stop.busy"
          @click="emit('stop')"
        >
          <span class="scale-[1.08333]">{{ stop.busy ? '正在停止生成' : '停止生成' }}</span>
        </Button>
      </div>
      <ComposerLayout :text="draft">
        <ComposerWriting
          ref="textareaRef"
          v-model="draft"
          :scope="scope"
          :spans="spans"
          :label="label"
          :disabled="disabled"
          :readonly="disabled || readonly"
          :loading="loading"
          :placeholder="voice.active || readonly ? '' : undefined"
          @edit="(value, marks) => emit('edit', value, marks)"
          @compositionstart="composing = true"
          @compositionend="composing = false"
          @keydown="handleTextareaKeydown"
        >
          <template #emptyTouch>
            <!-- 触点从按下起就落在非编辑层，长按判定前不触发系统选词。 -->
            <div
              v-if="!voice.disabled && (!voice.active || voice.holding)"
              aria-hidden="true"
              class="voice-touch absolute inset-0 touch-none select-none"
              @pointerdown.prevent="voice.down($event, true)"
              @pointermove="voice.move"
              @pointerup="voice.up"
              @pointercancel="voice.up"
              @lostpointercapture="voice.up"
              @touchstart.prevent
              @contextmenu.prevent
              @selectstart.prevent
              @vue:before-unmount="voice.detachField"
            />
          </template>
        </ComposerWriting>
        <template #tools>
          <Button
            v-if="voice.active"
            variant="ghost"
            size="icon"
            class="size-9 rounded-full text-[var(--text-primary)]"
            aria-label="取消录音"
            title="取消录音"
            @click="voice.cancel"
          >
            <X :size="23" :stroke-width="1.9" aria-hidden="true" />
          </Button>
          <slot v-else name="tools" />
        </template>
        <template v-if="voice.active" #recording>
          <VoiceInputStatus
            :phase="voice.phase"
            :seconds="voice.seconds"
            :levels="voice.levels"
            :slipping="voice.release === 'cancel'"
          />
        </template>
        <template #actions>
          <slot v-if="!voice.active" name="options" />
          <Button
            v-if="voice.enabled"
            :variant="voice.active ? 'accent' : 'ghost'"
            size="icon"
            class="voice-mic size-9 touch-none rounded-full"
            :disabled="voice.disabled || voice.phase === 'finishing'"
            :aria-disabled="voice.phase === 'starting' || undefined"
            :aria-label="voiceLabel"
            :title="voice.active ? voiceLabel : '点击录音，也可按住说话'"
            @pointerdown="voice.down($event)"
            @pointermove="voice.move"
            @pointerup="voice.up"
            @pointercancel="voice.up"
            @lostpointercapture="voice.up"
            @contextmenu.prevent
            @click="voice.phase !== 'starting' && voice.click($event)"
          >
            <Mic v-if="!voice.active" :size="20" aria-hidden="true" />
            <Square
              v-else-if="voice.phase === 'recording'"
              :size="15"
              fill="currentColor"
              aria-hidden="true"
            />
            <LoaderCircle v-else :size="18" class="motion-safe:animate-spin" aria-hidden="true" />
          </Button>
          <Button
            v-if="stop && !voice.active"
            variant="accent"
            data-testid="composer-stop-button"
            size="icon"
            class="size-9 rounded-full"
            :disabled="stop.disabled"
            :aria-label="stop.busy ? '正在停止生成' : (stop.label ?? '停止生成')"
            :aria-busy="stop.busy"
            :title="stop.busy ? '正在停止生成' : '停止生成'"
            @click="emit('stop')"
          >
            <LoaderCircle
              v-if="stop.busy"
              :size="18"
              aria-hidden="true"
              class="motion-safe:animate-spin"
            />
            <Square v-else :size="15" fill="currentColor" aria-hidden="true" />
          </Button>
          <ComposerSendButton v-if="!voice.active && send" v-bind="send" @click="emit('send')" />
        </template>
      </ComposerLayout>
    </div>
  </AttachmentDropZone>
</template>

<style scoped>
.voice-mic,
.voice-touch {
  -webkit-touch-callout: none;
}
.voice-touch {
  display: none;
  -webkit-user-select: none;
}
@media (any-pointer: coarse) {
  .voice-touch {
    display: block;
    cursor: text;
  }
}
</style>
