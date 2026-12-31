<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, ref } from 'vue';
import { ArrowDownLeft, ArrowUpRight, ChevronDown } from 'lucide-vue-next';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import type { SessionMessage } from '@/types/api';
const props = defineProps<{ message: SessionMessage }>();
const tr = useDisplayText();
const expanded = ref(false);
const label = { sent: '发给', received: '来自', failure: '发送失败' };
const references = computed(
  () => props.message.reference_sessions ?? props.message.references.map((name) => ({ name, model: null })),
);
</script>
<template>
  <div
    v-if="message.direction === 'shared'"
    class="flex max-w-full flex-wrap gap-1.5"
    data-session-note="shared"
  >
    <span
      v-for="(item, index) in references"
      :key="index"
      class="inline-flex max-w-full items-center gap-1.5 rounded-full bg-[var(--bg-surface)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
    >
      <ModelIcon :model="item.model" :size="15" />
      <span class="min-w-0 break-words">{{ item.name }}</span>
    </span>
  </div>
  <button
    v-else
    type="button"
    class="session-note my-2 block w-fit max-w-full cursor-pointer rounded-xl border px-3 py-2 text-left text-sm text-[var(--text-secondary)]"
    :data-session-note="message.direction"
    :aria-expanded="message.content ? expanded : undefined"
    @click="expanded = !expanded"
  >
    <span class="flex items-center gap-1.5 text-xs font-medium">
      <ArrowUpRight
        v-if="message.direction === 'sent'"
        :size="15"
        aria-hidden="true"
        class="shrink-0 text-[var(--accent-primary)]"
      />
      <ArrowDownLeft
        v-else-if="message.direction === 'received'"
        :size="15"
        aria-hidden="true"
        class="shrink-0 text-[var(--accent-primary)]"
      />
      <span class="shrink-0">{{ tr(label[message.direction]) }}</span>
      <ModelIcon :model="message.model" :size="15" />
      <span class="min-w-0 break-words text-[var(--text-primary)]">{{ message.name }}</span>
      <ChevronDown
        v-if="message.content"
        :size="14"
        class="shrink-0"
        :class="{ 'rotate-180': expanded }"
      />
    </span>
    <span
      v-if="message.content"
      class="mt-1 block whitespace-pre-wrap break-all text-[var(--text-primary)]"
      :class="{ 'line-clamp-3': !expanded }"
      >{{ message.content }}</span
    >
    <span
      v-if="expanded && references.length"
      class="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
    >
      {{ tr('附带') }}
      <span
        v-for="(item, index) in references"
        :key="index"
        class="inline-flex max-w-full items-center gap-1"
      >
        <ModelIcon :model="item.model" :size="14" />
        <span class="min-w-0 break-words">{{ item.name }}</span>
      </span>
    </span>
  </button>
</template>

<style scoped>
.session-note {
  background: var(--bg-subtle);
  border-color: color-mix(in srgb, var(--text-secondary) 32%, var(--border-default));
}
.session-note[data-session-note='received'] {
  margin-inline-start: auto;
  background: color-mix(in srgb, var(--accent-primary) 9%, var(--bg-surface));
  border-color: color-mix(in srgb, var(--accent-primary) 38%, var(--border-default));
  border-end-end-radius: var(--radius-sm);
}
</style>
