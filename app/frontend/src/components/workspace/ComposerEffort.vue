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

const marks = computed(() => {
  if (last.value < 1 || useList.value) return [];
  // 四档时每段分 13 格，两端各留一格给粗刻度和滑块，中间放 11 根细线。
  const divisions = Math.round(39 / last.value);
  const marks = [];
  for (let gap = 0; gap <= last.value; gap++) {
    const position = gap / last.value;
    marks.push({ position, stop: true });
    if (gap === last.value) break;
    for (let i = 1; i < divisions - 1; i++) {
      const tick = (gap + (i + 0.5) / divisions) / last.value;
      marks.push({ position: tick, stop: false });
    }
  }
  return marks;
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
    <div class="effort flex min-w-0 items-center justify-center text-center font-medium">
      <button
        v-if="invalid"
        data-field="effort"
        type="button"
        :disabled="saving || disabled"
        class="truncate rounded-md text-[var(--accent-primary)]"
        @click="emit('select', null)"
      >
        {{ tr('档位已失效，使用模型默认') }}
      </button>
      <select
        v-else-if="useList"
        :aria-label="tr('思考强度')"
        data-field="effort"
        class="curio-select h-[1.5em] w-full min-w-0 text-center"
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
  <div v-if="last > 0 && !useList && !invalid" class="flex h-[2.625em] items-center px-[0.375em]">
    <div class="slider" :style="{ '--progress': progress }" :title="tr(label)">
      <div class="scale" aria-hidden="true">
        <span
          v-for="mark in marks"
          :key="mark.position"
          :class="[mark.stop ? 'stop' : 'tick', { filled: mark.position < progress }]"
          :style="{ '--mark-position': mark.position }"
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
  grid-template-columns: 3.25em minmax(0, 1fr);
  grid-template-rows: auto auto;
  column-gap: 0.375em;
}
.effort {
  grid-area: 1 / 2;
  min-height: 1.5em;
  padding-inline: 0.5em;
}
.slider {
  --thumb-hit-size: 2em;
  --range-inset: 0.125em;
  position: relative;
  flex: 1;
  height: 2.25em;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-primary) 7%, var(--bg-surface));
}
.scale {
  position: absolute;
  /* 让两端刻度中心与原生滑块的可移动范围对齐。 */
  inset: 0 calc(var(--range-inset) + var(--thumb-hit-size) / 2);
}
.scale > * {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
  border-radius: 0.125em;
}
.scale > span {
  left: calc(100% * var(--mark-position));
  height: calc(0.375em + 0.875em * var(--mark-position));
}
.tick {
  width: 0.125em;
  background: color-mix(in srgb, var(--text-primary) 23%, transparent);
}
.stop {
  width: 0.3125em;
  background: var(--text-muted);
}
.scale .filled {
  background: var(--accent-primary);
}
.handle {
  left: calc(100% * var(--progress));
  width: calc(0.5em + 0.1875em * var(--progress));
  height: calc(0.875em + 0.9375em * var(--progress));
  border-radius: 999px;
  background: var(--effort-thumb);
  box-shadow: 0 1px 4px rgb(0 0 0 / 16%);
}
.slider:has(input:focus-visible) {
  outline: 2px solid var(--accent-primary);
  outline-offset: 2px;
}
.slider:has(input:disabled) {
  opacity: 0.55;
}
.slider:has(input:enabled:hover) .handle {
  box-shadow: 0 2px 6px rgb(0 0 0 / 18%);
}
@media (prefers-reduced-motion: no-preference) {
  .handle {
    transition:
      left 140ms var(--ease-standard),
      width 140ms var(--ease-standard),
      height 140ms var(--ease-standard),
      box-shadow 140ms;
  }
  .scale span {
    transition: background-color 140ms;
  }
}
/* The native range owns pointer, touch and keyboard interaction. */
input {
  position: absolute;
  inset: -0.1875em var(--range-inset);
  width: calc(100% - 2 * var(--range-inset));
  height: 2.625em;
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
  width: var(--thumb-hit-size);
  height: var(--thumb-hit-size);
}
input::-moz-range-thumb {
  width: var(--thumb-hit-size);
  height: var(--thumb-hit-size);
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
