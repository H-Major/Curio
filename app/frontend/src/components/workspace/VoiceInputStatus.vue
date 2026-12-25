<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { X } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';

const props = defineProps<{
  phase: 'idle' | 'starting' | 'recording' | 'finishing';
  seconds: number;
  transcript: string;
  levels: number[];
  slipping: boolean;
}>();
defineEmits<{ cancel: [] }>();
const preview = ref<HTMLElement>();
watch(
  () => props.transcript,
  () => {
    if (preview.value) preview.value.scrollTop = preview.value.scrollHeight;
  },
  { flush: 'post' },
);
const label = computed(() => {
  if (props.slipping) return '松开取消';
  if (props.phase === 'starting') return '正在打开麦克风…';
  if (props.phase === 'finishing') return '正在识别…';
  return '录音中';
});
const pad = (n: number) => String(n).padStart(2, '0');
</script>

<template>
  <div class="mb-1 min-w-0 px-1 text-sm" data-voice-active>
    <p
      v-if="transcript"
      ref="preview"
      class="max-h-24 overflow-auto whitespace-pre-wrap break-words px-1 py-1 text-[var(--text-secondary)]"
      aria-live="polite"
    >
      {{ transcript }}
    </p>
    <div
      class="flex items-center gap-2 text-xs"
      :class="slipping ? 'text-[var(--status-danger)]' : 'text-[var(--accent-primary)]'"
    >
      <span role="status">{{ label }}</span>
      <span v-if="phase === 'recording'" class="tabular-nums"
        >{{ pad(Math.floor(seconds / 60)) }}:{{ pad(seconds % 60) }}</span
      >
      <div
        aria-hidden="true"
        class="flex h-6 min-w-0 flex-1 items-center justify-center gap-0.5 overflow-hidden"
      >
        <span
          v-for="(level, index) in levels"
          :key="index"
          class="w-0.5 rounded-full bg-current"
          :style="{ height: 2 + level * 20 + 'px' }"
        />
      </div>
      <Button
        size="icon"
        variant="ghost"
        aria-label="取消语音输入"
        title="取消语音输入"
        @click="$emit('cancel')"
        ><X :size="16"
      /></Button>
    </div>
  </div>
</template>
