<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { Check, ChevronDown } from 'lucide-vue-next';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { harnessIconKey, harnessLabel } from '@/lib/harnessLabel';
import { useSettingsStore } from '@/stores';

defineProps<{ modelValue: string; disabled?: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [id: string] }>();
const settings = useSettingsStore();
</script>

<template>
  <DropdownMenu side="top" :disabled="disabled" class="min-w-32">
    <template #trigger="{ open }">
      <button
        type="button"
        data-testid="harness-picker-trigger"
        :disabled="disabled"
        :aria-label="`选择 Harness，当前为 ${harnessLabel(modelValue)}`"
        :aria-expanded="open"
        aria-haspopup="menu"
        class="flex h-7 items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        <HarnessIcon v-if="modelValue" :harness="harnessIconKey(modelValue)" :size="16" />
        {{ harnessLabel(modelValue) }}
        <ChevronDown
          :size="13"
          :stroke-width="1.75"
          class="text-[var(--text-muted)] transition-transform"
          :class="{ 'rotate-180': open }"
        />
      </button>
    </template>
    <template #default="{ close }">
      <p v-if="!settings.availableHarnessIds.length" role="status" class="px-2 py-1 text-xs">
        <template v-if="settings.isInitialized">还没有可用的 Harness</template>
        <ContentSkeleton v-else shape="line" class="w-20" />
      </p>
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
        <HarnessIcon :harness="harnessIconKey(id)" :size="16" />
        <span class="flex-1">{{ harnessLabel(id) }}</span>
        <Check v-if="id === modelValue" :size="13" :stroke-width="2" />
      </button>
    </template>
  </DropdownMenu>
</template>
