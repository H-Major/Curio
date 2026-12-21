<script setup lang="ts">
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { useSettingsStore } from '@/stores';

defineProps<{
  purpose: 'title' | 'summary';
  harness: string;
  canClear: boolean;
}>();
const emit = defineEmits<{ selectHarness: [id: string]; clear: [] }>();
const settings = useSettingsStore();
</script>

<template>
  <div class="@container">
    <div
      class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 @min-[30rem]:grid-cols-[6.25rem_minmax(0,1fr)_auto]"
    >
      <select
        :value="harness"
        :aria-label="purpose === 'title' ? '标题 Harness' : '摘要 Harness'"
        class="w-[6.25rem] rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
        :disabled="settings.isSavingSettings"
        @change="emit('selectHarness', ($event.target as HTMLSelectElement).value)"
      >
        <option v-if="!harness" value="" disabled>选择工具</option>
        <option
          v-if="harness && !settings.configuredHarnessIds.includes(harness)"
          :value="harness"
          disabled
        >
          {{ harness }}
        </option>
        <option v-for="id in settings.configuredHarnessIds" :key="id" :value="id">
          {{ harnessLabel(id) }}
        </option>
      </select>
      <slot name="source" />
      <div
        class="col-span-full grid min-w-0 items-center gap-2 @min-[25rem]:grid-cols-[minmax(0,1fr)_11rem]"
        :class="{ '@min-[30rem]:col-span-1': !$slots.source }"
      >
        <slot />
      </div>
      <Button
        v-if="canClear"
        class="col-start-2 row-start-1 justify-self-end @min-[30rem]:col-start-3"
        size="xs"
        variant="ghost"
        :aria-label="purpose === 'title' ? '清空标题辅助' : '清空分支摘要'"
        :disabled="settings.isSavingSettings"
        @click="emit('clear')"
        >清空</Button
      >
    </div>
  </div>
</template>
