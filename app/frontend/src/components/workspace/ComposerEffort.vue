<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, nextTick, ref, watch } from 'vue';
import { effortLabel, sortEfforts } from '@/lib/effortOrder';
import type { ModelCapability } from '@/types/api';

const tr = useDisplayText();

const props = defineProps<{
  model?: ModelCapability;
  effort: string | null;
  needsEffort?: boolean;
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
  props.needsEffort
    ? -1
    : levels.value.findIndex((level) => level.value === (props.effort ?? props.model?.default_effort)),
);
const invalid = computed(() => props.effort !== null && selected.value < 0);
const useList = computed(
  () => last.value > 10 || levels.value.some((level) => effortLabel(level).length > 16),
);
const index = computed(() => preview.value ?? selected.value);
const label = computed(() => {
  if (!props.model) return '请先选择模型';
  if (!props.model.supports_effort) return effortLabel();
  if (!levels.value.length) return '暂无可选档位';
  if (props.needsEffort && index.value < 0) return '选强度';
  const level = levels.value[index.value];
  return !level && props.effort ? '请重选' : effortLabel(level);
});

// 每两档之间等分刻度，整体密度接近原来的 24 等分。
const marks = computed(() => {
  if (last.value < 1 || useList.value) return [];
  const divisions = Math.round(24 / last.value);
  const total = last.value * divisions;
  // 最后一格是圆点，最右侧竖线在倒数第二格。
  const tickHeight = 5 + 12 * ((total - 1) / total);
  return Array.from({ length: total + 1 }, (_, i) => {
    const stop = i % divisions === 0;
    return { position: i / total, stop, height: stop ? 10 : tickHeight };
  });
});
const progress = computed(() => (last.value > 0 ? Math.max(index.value, 0) / last.value : 0));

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
        <option v-for="(level, i) in levels" :key="level.value" :value="i">{{ effortLabel(level) }}</option>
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
        <span class="sr-only">{{ tr('思考强度') }}</span>{{ tr(label) }}
      </span>
    </div>
    <slot name="model" />
  </div>
  <div v-if="last > 0 && !useList && !invalid" class="flex h-[2.625rem] items-center px-1.5">
    <div class="slider" :style="{ '--position': progress * 100 + '%' }" :title="tr(label)">
      <div class="scale" aria-hidden="true">
        <span
          v-for="mark in marks"
          :key="mark.position"
          :class="[mark.stop ? 'stop' : 'tick', { filled: mark.position < progress }]"
          :style="{
            left: mark.position * 100 + '%',
            height: mark.height + 'px',
          }"
        />
        <div class="handle" />
      </div>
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
  /* 滑块、档位圆点和原生 range 共用同一段可移动距离。 */
  inset: 0 calc(2px + var(--handle-width) / 2);
}
.scale > * {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
}
.tick {
  width: 2px;
  border-radius: 2px;
  background: color-mix(in srgb, var(--text-primary) 23%, transparent);
}
.stop {
  aspect-ratio: 1;
  border-radius: 50%;
  background: var(--text-muted);
}
.scale .filled {
  background: var(--accent-primary);
}
.handle {
  left: var(--position);
  width: var(--handle-width);
  height: var(--handle-width);
  border-radius: 50%;
  background: var(--effort-thumb);
  border: 1px solid color-mix(in srgb, var(--text-muted) 70%, var(--effort-thumb));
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
      box-shadow 140ms;
  }
  .scale span {
    transition: background-color 140ms;
  }
}
/* The native range owns pointer, touch and keyboard interaction. */
input {
  position: absolute;
  inset: -3px 2px;
  width: calc(100% - 4px);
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
