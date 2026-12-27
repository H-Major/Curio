<script setup lang="ts">
import { ref } from 'vue';
import { SlidersHorizontal } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { harnessIconKey, harnessLabel } from '@/lib/harnessLabel';
import ModelEffortPicker from './ModelEffortPicker.vue';

const props = defineProps<{
  harnessIds: string[];
  harnessId: string;
  model: string | null;
  effort: string | null;
  disabled: boolean;
}>();
const emit = defineEmits<{
  harness: [id: string];
  model: [id: string];
  effort: [value: string | null];
}>();
const harness = ref<HTMLSelectElement>();
const picker = ref<InstanceType<typeof ModelEffortPicker>>();

function changeHarness(event: Event) {
  const control = event.currentTarget as HTMLSelectElement;
  const id = control.value;
  // Keep displaying the committed selection if the async switch is rejected.
  control.value = props.harnessId;
  if (!props.disabled && props.harnessIds.includes(id)) emit('harness', id);
}

defineExpose({
  focus(field: 'harness' | 'model' | 'effort') {
    if (field !== 'harness') return picker.value?.focus(field) ?? false;
    if (!harness.value || harness.value.disabled) return false;
    harness.value.focus();
    return true;
  },
});
</script>

<template>
  <section
    aria-label="开始提问"
    class="mb-2 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-3 @min-[34rem]:px-4"
  >
    <div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <h2 class="flex items-center gap-2 text-sm font-medium text-[var(--text-primary)]">
        <SlidersHorizontal :size="16" class="text-[var(--accent-primary)]" aria-hidden="true" />
        选个模型，开始提问
      </h2>
      <ul aria-label="已检测到的可用 Harness" class="flex flex-wrap gap-1.5">
        <li
          v-for="id in harnessIds"
          :key="id"
          class="flex min-w-0 items-center gap-1.5 rounded-full px-2 py-1 text-xs"
          :class="id === harnessId
            ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
            : 'bg-[var(--bg-surface)] text-[var(--text-secondary)]'"
        >
          <HarnessIcon :harness="harnessIconKey(id)" :size="13" />
          <span class="break-words [overflow-wrap:anywhere]">{{ harnessLabel(id) }}</span>
        </li>
      </ul>
    </div>

    <div class="mt-3 grid grid-cols-2 gap-x-2 gap-y-2.5 @min-[34rem]:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,1fr)]">
      <label class="col-span-full block min-w-0 @min-[34rem]:col-span-1">
        <span class="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">Harness</span>
        <select
          ref="harness"
          class="curio-select h-11 w-full min-w-0 pl-3 text-sm"
          :value="harnessId"
          :disabled="disabled"
          @change="changeHarness"
        >
          <option value="" disabled>请选择 Harness</option>
          <option v-for="id in harnessIds" :key="id" :value="id">{{ harnessLabel(id) }}</option>
        </select>
      </label>

      <ModelEffortPicker
        ref="picker"
        :harness-id="harnessId"
        :model="model"
        :effort="effort"
        :disabled="disabled || !harnessId"
        embedded
        form-fields
        menu-side="top"
        @update:model="emit('model', $event)"
        @update:effort="emit('effort', $event)"
      />
    </div>
  </section>
</template>
