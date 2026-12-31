<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, nextTick, ref, watch } from 'vue';
import { sortEfforts } from '@/lib/effortOrder';
import type { ModelCapability } from '@/types/api';

const tr = useDisplayText();

const props = defineProps<{
  model?: ModelCapability;
  effort: string | null;
  disabled: boolean;
  saving: boolean;
}>();
const emit = defineEmits<{ select: [value: string | null] }>();
const levels = computed(() =>
  props.model?.supports_effort ? sortEfforts(props.model.efforts) : [],
);
const last = computed(() => levels.value.length - 1);
const preview = ref<number>();
const selected = computed(() =>
  levels.value.findIndex((level) => level.value === (props.effort ?? props.model?.default_effort)),
);
const invalid = computed(() => props.effort !== null && selected.value < 0);
const useList = computed(
  () => last.value > 10 || levels.value.some((level) => level.label.length > 16),
);
const index = computed(() => preview.value ?? selected.value);
const label = computed(() => {
  if (!props.model) return '请先选择模型';
  if (!props.model.supports_effort) return '默认';
  if (!levels.value.length) return '暂无可选档位';
  return levels.value[index.value]?.label ?? (props.effort ? '请重选' : '模型默认');
});

// Decorative ticks stay evenly spaced regardless of the number of model options.
const ticks = Array.from({ length: 25 }, (_, i) => i / 24);
const progress = computed(() => (last.value > 0 ? Math.max(index.value, 0) / last.value : 0));
const shortLabel = computed(() => tr(label.value).replace(/（[a-z]+）$/i, ''));

// Drag locally. Keep the chosen stop visible until the branch confirms or rejects the change.
watch(
  [() => props.model?.id, () => props.saving],
  ([id, saving], [previousId]) => {
    if (id !== previousId || !saving) preview.value = undefined;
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
  <div class="summary">
    <slot name="harness" />
    <div class="effort flex min-w-0 items-center justify-center px-2 text-center font-medium">
      <button
        v-if="invalid"
        data-field="effort"
        type="button"
        :disabled="saving || disabled"
        class="truncate rounded-md text-sm text-[var(--accent-primary)]"
        @click="emit('select', null)"
      >
        {{ tr('档位已失效，使用模型默认') }}
      </button>
      <select
        v-else-if="useList"
        :aria-label="tr('思考强度')"
        data-field="effort"
        class="curio-select h-8 w-full min-w-0 text-center text-sm"
        :disabled="saving || disabled"
        :value="selected"
        @change="choose(Number(($event.target as HTMLSelectElement).value))"
      >
        <option v-if="selected < 0" disabled :value="-1">{{ tr(label) }}</option>
        <option v-for="(level, i) in levels" :key="level.value" :value="i">{{ tr(level.label) }}</option>
      </select>
      <button
        v-else-if="last === 0 && selected < 0"
        type="button"
        data-field="effort"
        class="truncate rounded-md text-[var(--accent-primary)]"
        :disabled="disabled || saving"
        @click="choose(0)"
      >
        {{ tr('选择') }} {{ tr(levels[0].label) }}
      </button>
      <span v-else class="truncate" :title="tr(label)">
        <span class="sr-only">{{ tr('思考强度') }}</span>{{ shortLabel }}
      </span>
    </div>
    <slot name="model" />
  </div>
  <div v-if="last > 0 && !useList && !invalid" class="flex h-[2.625rem] items-center px-1.5">
    <div class="slider" :style="{ '--position': progress * 100 + '%' }" :title="tr(label)">
      <div class="scale" aria-hidden="true">
        <span
          v-for="tick in ticks"
          :key="tick"
          :style="{ height: 5 + 12 * tick + 'px' }"
          :class="{ filled: tick < progress }"
        />
      </div>
      <div class="handle" aria-hidden="true" />
      <input
        type="range"
        data-field="effort"
        :aria-label="tr('思考强度')"
        :aria-valuetext="tr(label)"
        min="0"
        :max="last"
        step="1"
        :value="Math.max(0, index)"
        :disabled="disabled || saving"
        @input="preview = position($event)"
        @change="choose(position($event))"
        @click="index < 0 && choose(0)"
        @keydown.enter.prevent="index < 0 && choose(0)"
        @pointercancel="preview = undefined"
      />
    </div>
  </div>
</template>

<style scoped>
.summary {
  display: grid;
  grid-template-columns: 3.25rem minmax(0, 1fr);
  grid-template-rows: auto auto;
  column-gap: 0.375rem;
  margin-bottom: 0.125rem;
}
.effort {
  grid-area: 1 / 2;
  min-height: 1.625rem;
}
.slider {
  --handle-width: 32px;
  --track: color-mix(in srgb, var(--text-primary) 7%, var(--bg-surface));
  position: relative;
  flex: 1;
  height: 36px;
  border-radius: 999px;
  background: var(--track);
}
.scale {
  position: absolute;
  inset: 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.scale span {
  width: 2px;
  border-radius: 2px;
  background: color-mix(in srgb, var(--text-primary) 23%, transparent);
}
.scale .filled {
  background: var(--accent-primary);
}
.handle {
  position: absolute;
  inset-block: 2px;
  left: clamp(2px, var(--position), 100% - 2px);
  transform: translateX(calc(-1 * var(--position)));
  width: var(--handle-width);
  border-radius: inherit;
  background: var(--switch-thumb);
  box-shadow:
    0 1px 4px rgb(0 0 0 / 16%),
    0 0 0 2px var(--track);
}
.slider:has(input:focus-visible) {
  outline: 2px solid var(--accent-primary);
  outline-offset: 2px;
}
.slider:has(input:disabled) {
  opacity: 0.55;
}
.slider:has(input:enabled:hover) .handle {
  box-shadow:
    0 2px 6px rgb(0 0 0 / 18%),
    0 0 0 2px var(--track);
}
@media (prefers-reduced-motion: no-preference) {
  .handle {
    transition:
      left 140ms var(--ease-standard),
      transform 140ms var(--ease-standard),
      box-shadow 140ms;
  }
  .scale span {
    transition: background-color 140ms;
  }
}
/* The native range owns pointer, touch and keyboard interaction. */
input {
  position: absolute;
  inset: -3px 0;
  width: 100%;
  height: 42px;
  appearance: none;
  opacity: 0;
  cursor: grab;
}
input:active {
  cursor: grabbing;
}
input:disabled {
  cursor: default;
}
input::-webkit-slider-thumb {
  appearance: none;
  width: var(--handle-width);
  height: 32px;
}
input::-moz-range-thumb {
  width: var(--handle-width);
  height: 32px;
  border: none;
}
@media (forced-colors: active) {
  .scale,
  .handle {
    display: none;
  }
  input {
    appearance: auto;
    opacity: 1;
  }
}
button:enabled {
  cursor: pointer;
}
</style>
