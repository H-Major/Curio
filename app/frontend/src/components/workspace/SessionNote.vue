<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, ref } from 'vue';
import { ArrowDownLeft, ArrowUpRight, ChevronDown } from 'lucide-vue-next';
import SessionTag from './SessionTag.vue';
import type { SessionLabel, SessionMessage } from '@/types/api';
const props = defineProps<{ message: SessionMessage }>();
const tr = useDisplayText();
const expanded = ref(false);
const label = { sent: '发给', received: '来自', failure: '发送失败' };
const references = computed<SessionLabel[]>(
  () => props.message.reference_sessions ?? props.message.references.map((name) => ({ name })),
);
const hasProjects = computed(() => references.value.some((item) => item.project));
</script>
<template>
  <component
    :is="hasProjects ? 'button' : 'span'"
    v-if="message.direction === 'shared'"
    :type="hasProjects ? 'button' : undefined"
    class="block max-w-full text-left"
    :class="{ 'cursor-pointer': hasProjects }"
    data-session-note="shared"
    :aria-expanded="hasProjects ? expanded : undefined"
    @click="expanded = !expanded"
  >
    <span class="flex items-center gap-1.5">
      <span class="flex min-w-0 flex-wrap gap-1.5">
        <SessionTag
          v-for="(item, index) in references"
          :key="index"
          :session="item"
          :expanded="expanded"
        />
      </span>
      <ChevronDown
        v-if="hasProjects"
        :size="14"
        class="shrink-0 text-[var(--text-secondary)]"
        :class="{ 'rotate-180': expanded }"
      />
    </span>
    <slot />
  </component>
  <button
    v-else
    type="button"
    class="session-note my-2 block w-fit max-w-full cursor-pointer rounded-xl border px-3 py-2 text-left text-sm text-[var(--text-secondary)]"
    :data-session-note="message.direction"
    :aria-expanded="message.content ? expanded : undefined"
    @click="expanded = !expanded"
  >
    <span class="flex items-center gap-1.5 text-xs font-medium">
      <SessionTag :session="message" :expanded="expanded">
        <component
          :is="message.direction === 'sent' ? ArrowUpRight : ArrowDownLeft"
          v-if="message.direction !== 'failure'"
          :size="15"
          aria-hidden="true"
          class="shrink-0 text-[var(--accent-primary)]"
        />
        <span class="shrink-0">{{ tr(label[message.direction]) }}</span>
      </SessionTag>
      <ChevronDown
        v-if="message.content"
        :size="14"
        class="shrink-0"
        :class="{ 'rotate-180': expanded }"
      />
    </span>
    <span
      v-if="message.content"
      class="mt-1 whitespace-pre-wrap break-all text-[var(--text-primary)]"
      :class="expanded ? 'block' : 'line-clamp-3'"
      >{{ message.content }}</span
    >
    <span
      v-if="expanded && references.length"
      class="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
    >
      {{ tr('附带') }}
      <SessionTag v-for="(item, index) in references" :key="index" :session="item" expanded />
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
