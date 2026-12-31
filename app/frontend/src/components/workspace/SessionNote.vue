<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { ref } from 'vue';
import { ArrowDownLeft, ArrowUpRight, ChevronDown, MessagesSquare } from 'lucide-vue-next';
import type { SessionMessage } from '@/types/api';
defineProps<{ message: SessionMessage }>();
const tr = useDisplayText();
const expanded = ref(false);
const label = { shared: '引用', sent: '发给', received: '来自', failure: '发送失败' };
</script>
<template>
  <button
    type="button"
    class="my-2 block w-fit max-w-full rounded-xl bg-[var(--bg-subtle)] px-3 py-2 text-left text-sm text-[var(--text-secondary)]"
    :aria-expanded="expanded"
    @click="expanded = !expanded"
  >
    <span class="flex items-center gap-1.5 text-xs font-medium">
      <component
        :is="
          message.direction === 'sent'
            ? ArrowUpRight
            : message.direction === 'received'
              ? ArrowDownLeft
              : MessagesSquare
        "
        :size="15"
        class="text-[var(--accent-primary)]"
      />
      {{ tr(label[message.direction]) }} {{ message.name || message.references.join('、') }}
      <ChevronDown v-if="message.content" :size="14" :class="{ 'rotate-180': expanded }" />
    </span>
    <span
      v-if="message.content"
      class="mt-1 block whitespace-pre-wrap break-all text-[var(--text-primary)]"
      :class="{ 'line-clamp-3': !expanded }"
      >{{ message.content }}</span
    >
    <span v-if="expanded && message.content && message.references.length" class="text-xs"
      >{{ tr('附带') }} {{ message.references.join('、') }}</span
    >
  </button>
</template>
