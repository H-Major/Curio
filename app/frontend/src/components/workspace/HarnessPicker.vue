<script setup lang="ts">
import { Check, ChevronDown } from 'lucide-vue-next';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import { useSettingsStore } from '@/stores';

defineProps<{ modelValue: string; disabled?: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [id: string] }>();
const settings = useSettingsStore();

const labels: Record<string, string> = { codex: 'Codex', fake: 'Fake' };
</script>

<template>
  <DropdownMenu side="top" :disabled="disabled" class="min-w-32">
    <template #trigger="{ open }">
      <button
        type="button"
        data-testid="harness-picker-trigger"
        :disabled="disabled"
        :aria-label="`选择 Harness，当前为 ${labels[modelValue] ?? modelValue}`"
        :aria-expanded="open"
        aria-haspopup="menu"
        class="flex h-7 items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {{ labels[modelValue] ?? modelValue }}
        <ChevronDown
          :size="13"
          :stroke-width="1.75"
          class="text-[var(--text-muted)] transition-transform"
          :class="{ 'rotate-180': open }"
        />
      </button>
    </template>
    <template #default="{ close }">
      <button
        v-for="id in settings.availableHarnessIds"
        :key="id"
        type="button"
        role="menuitemradio"
        :aria-checked="id === modelValue"
        :data-testid="`harness-option-${id}`"
        class="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-xs"
        :class="
          id === modelValue
            ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
            : 'text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]'
        "
        @click="
          emit('update:modelValue', id);
          close();
        "
      >
        {{ labels[id] ?? id }}
        <Check v-if="id === modelValue" :size="13" :stroke-width="2" />
      </button>
    </template>
  </DropdownMenu>
</template>
