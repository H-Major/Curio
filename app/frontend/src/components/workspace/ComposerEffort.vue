<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { Brain } from 'lucide-vue-next';
import type { ModelCapability } from '@/types/api';

const props = defineProps<{
  model?: ModelCapability;
  effort: string | null;
  disabled: boolean;
  saving: boolean;
}>();
const emit = defineEmits<{ select: [value: string] }>();
const levels = computed(() => (props.model?.supports_effort ? props.model.efforts : []));
const last = computed(() => levels.value.length - 1);
const preview = ref<number>();
const selected = computed(() => levels.value.findIndex((level) => level.value === props.effort));
const index = computed(() => preview.value ?? selected.value);
const label = computed(() => {
  if (!props.model) return '请先选择模型';
  if (!props.model.supports_effort) return '默认';
  if (!levels.value.length) return '暂无可选档位';
  return levels.value[index.value]?.label ?? '请选择';
});

// Drag locally. Keep the chosen stop visible until the branch confirms or rejects the change.
watch(
  () => props.saving,
  (saving) => {
    if (!saving) preview.value = undefined;
  },
);

async function choose(position: number) {
  const level = levels.value[position];
  if (!level || props.disabled || props.saving) return;
  preview.value = position;
  if (position !== selected.value) emit('select', level.value);
  await nextTick();
  if (!props.saving) preview.value = undefined;
}

function position(event: Event) {
  return (event.target as HTMLInputElement).valueAsNumber;
}
</script>

<template>
  <div>
    <div class="flex items-center gap-2.5">
      <Brain :size="17" :stroke-width="1.7" aria-hidden="true" />
      <span class="shrink-0">思考强度</span>
      <button
        v-if="last === 0 && selected < 0"
        type="button"
        data-field="effort"
        class="ml-auto truncate rounded-full bg-[var(--bg-subtle)] px-3 py-1 text-xs"
        :disabled="disabled || saving"
        @click="choose(0)"
      >
        选择 {{ levels[0].label }}
      </button>
      <span v-else class="ml-auto truncate text-[13px] text-[var(--text-secondary)]" :title="label">
        {{ label }}
      </span>
    </div>
    <template v-if="last > 0">
      <div class="slider relative flex h-9 items-center px-2.5">
        <div class="relative h-1 w-full rounded-full bg-[var(--border-default)]" aria-hidden="true">
          <div
            class="h-full rounded-full bg-[var(--text-primary)]"
            :style="{ width: (Math.max(0, index) / last) * 100 + '%' }"
          />
          <span
            v-for="(level, i) in levels"
            :key="level.value"
            class="absolute top-1/2 size-1 -translate-x-1/2 -translate-y-1/2 rounded-full"
            :class="i < index ? 'bg-[var(--bg-surface)]' : 'bg-[var(--border-strong)]'"
            :style="{ left: (i / last) * 100 + '%' }"
          />
        </div>
        <input
          type="range"
          data-field="effort"
          aria-label="思考强度"
          :aria-valuetext="label"
          min="0"
          :max="last"
          step="1"
          :value="Math.max(0, index)"
          :disabled="disabled || saving"
          :class="{ pending: index < 0 }"
          class="absolute inset-0 h-full w-full cursor-pointer appearance-none rounded-lg bg-transparent disabled:cursor-default"
          @input="preview = position($event)"
          @change="choose(position($event))"
          @click="index < 0 && choose(0)"
          @keydown.enter.prevent="index < 0 && choose(0)"
          @pointercancel="preview = undefined"
        />
      </div>
      <div class="flex justify-between gap-1">
        <template v-for="(level, i) in levels" :key="level.value">
          <button
            v-if="last <= 3 || i === 0 || i === last"
            type="button"
            class="min-w-0 flex-1 truncate rounded text-xs leading-6 text-[var(--text-muted)] first:text-left last:text-right enabled:hover:text-[var(--text-primary)] aria-pressed:text-[var(--text-primary)]"
            :title="level.label"
            :aria-pressed="index === i"
            :data-testid="`effort-option-${level.value}`"
            :disabled="disabled || saving"
            @click="choose(i)"
          >
            {{ level.label.replace(/（[a-z]+）$/i, '') }}
          </button>
        </template>
      </div>
    </template>
  </div>
</template>

<style scoped>
.slider:has(input:disabled) {
  opacity: 0.55;
}
input {
  --thumb-color: var(--text-primary);
}
input.pending {
  --thumb-color: var(--bg-surface);
}
input::-webkit-slider-thumb {
  appearance: none;
  width: 20px;
  height: 20px;
  background: var(--thumb-color);
  border-radius: 50%;
  border: 2px solid var(--bg-surface);
  box-shadow: 0 1px 5px rgb(0 0 0 / 25%);
}
input::-moz-range-thumb {
  box-sizing: border-box;
  width: 20px;
  height: 20px;
  background: var(--thumb-color);
  border-radius: 50%;
  border: 2px solid var(--bg-surface);
  box-shadow: 0 1px 5px rgb(0 0 0 / 25%);
}
button:enabled {
  cursor: pointer;
}
</style>
