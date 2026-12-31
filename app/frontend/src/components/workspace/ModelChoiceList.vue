<script setup lang="ts">
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { Check, ChevronDown } from 'lucide-vue-next';
import { useModelChoiceGroups } from '@/composables/useModelChoices';
import { harnessLabel } from '@/lib/harnessLabel';
import type { ModelCapability } from '@/types/api';
import ModelPages from './ModelPages.vue';

defineProps<{
  harnessId?: string;
  models: ModelCapability[];
  selected: string | null;
  menu?: boolean;
}>();
defineEmits<{ select: [id: string] }>();
const modelGroups = useModelChoiceGroups();
</script>

<template>
  <ModelPages v-slot="{ visible }" :harness-id="harnessId">
    <div
      v-for="group in modelGroups(
        models.filter((m) => visible(m.id)),
        selected,
        harnessId ? harnessLabel(harnessId) : '',
      )"
      :key="group.key"
      role="group"
      :aria-label="group.label"
      class="model-group"
    >
      <div
        v-if="group.label"
        class="sticky top-0 z-10 truncate bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--text-muted)]"
        :title="group.label"
      >
        {{ group.label }}
      </div>
      <button
        v-for="m in group.items"
        :key="m.id"
        type="button"
        :role="menu ? 'menuitem' : undefined"
        :data-testid="`model-option-${m.id}`"
        :disabled="!m.available"
        :aria-expanded="m.expanded"
        :title="m.label"
        class="flex w-full scroll-mt-7 items-center justify-between gap-2 rounded-[var(--radius-sm)] pl-4 pr-2.5 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-55"
        :class="[
          menu ? 'py-1.5 text-xs' : 'py-2.5 text-sm',
          selected === m.id
            ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
            : 'text-[var(--text-primary)] enabled:hover:bg-[var(--bg-subtle)]',
        ]"
        @click="m.toggle ? m.toggle() : $emit('select', m.id)"
      >
        <ModelIcon :model="m.sourceGroup ?? m" />
        <span class="min-w-0 flex-1 [overflow-wrap:anywhere]">{{ m.label }}</span>
        <ChevronDown v-if="m.toggle" :size="13" :class="m.expanded && 'rotate-180'" />
        <Check v-else-if="selected === m.id" :size="13" class="shrink-0" />
      </button>
    </div>
  </ModelPages>
</template>

<style scoped>
.model-group + .model-group {
  margin-top: 0.25rem;
  border-top: 1px solid var(--border-default);
  padding-top: 0.25rem;
}
</style>
