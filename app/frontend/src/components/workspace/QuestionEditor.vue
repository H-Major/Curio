<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import AttachmentChip from '@/components/attachments/AttachmentChip.vue';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useSendShortcut } from '@/composables/useSendShortcut';
import type { Attachment, QuestionEdit, QuestionFiles } from '@/types/api';
import type { ViewportRect } from '@/lib/floatingPosition';
import ComposerWriting from './ComposerWriting.vue';
import { sameSpans, type PathSpan } from '@/lib/pathSpans';
import SessionNote from './SessionNote.vue';

const props = defineProps<{
  question: string;
  spans?: PathSpan[];
  files: QuestionFiles | null;
  busy: boolean;
}>();
const emit = defineEmits<{
  cancel: [];
  send: [edit?: QuestionEdit];
  preview: [payload: { attachment: Attachment; rect: ViewportRect }];
}>();

const input = ref<InstanceType<typeof ComposerWriting>>();
const text = ref(props.question);
const marks = ref(props.spans ?? []);
const removed = ref<string[]>([]);
const attachments = computed(
  () =>
    props.files?.attachments.filter((file) => !removed.value.includes(file.attachment_id)) ?? [],
);

function send() {
  if (props.busy || !text.value.trim()) return;
  if (text.value === props.question && sameSpans(marks.value, props.spans) && !removed.value.length)
    emit('send');
  else
    emit('send', {
      question: text.value,
      ...(marks.value.length || props.spans?.length ? { path_spans: marks.value } : {}),
      removed_attachment_ids: [...removed.value],
    });
}

const onEnter = useSendShortcut(send);
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !event.isComposing && event.keyCode !== 229 && !props.busy) {
    event.stopPropagation();
    emit('cancel');
  } else onEnter(event);
}

onMounted(() => {
  input.value?.focus();
  input.value?.el?.scrollIntoView?.({ block: 'nearest' });
});
</script>

<template>
  <div
    class="w-full rounded-[22px] bg-[var(--bg-user-bubble)] px-4 py-3 text-[var(--text-primary)] focus-within:ring-1 focus-within:ring-[var(--control-outline)]"
    :aria-busy="busy"
  >
    <SessionNote v-if="files?.session_message" :message="files.session_message" class="mb-2" />
    <ComposerWriting
      ref="input"
      :model-value="text"
      :spans="marks"
      label="重新编辑问题"
      :readonly="busy"
      @edit="
        (value, spans) => {
          text = value;
          marks = spans;
        }
      "
      @keydown="keydown"
    />
    <div v-if="attachments.length" class="mt-2 flex flex-wrap gap-1.5">
      <AttachmentChip
        v-for="file in attachments"
        :key="file.attachment_id"
        mode="draft"
        remove-only
        :name="file.name"
        :size-bytes="file.size_bytes"
        :attachment="file"
        :disabled="busy"
        @preview="emit('preview', { attachment: file, rect: $event })"
        @remove="removed.push(file.attachment_id)"
      />
    </div>
    <div class="mt-2 flex justify-end gap-1.5">
      <Button size="xs" variant="outline" :disabled="busy" @click="emit('cancel')">取消</Button>
      <Button size="xs" :disabled="busy || !text.trim()" aria-label="发送" @click="send">
        <PulseDots v-if="busy" />
        <template v-else>发送</template>
      </Button>
    </div>
  </div>
</template>
