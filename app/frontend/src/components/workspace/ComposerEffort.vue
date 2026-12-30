<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, nextTick, ref, watch } from 'vue';
import { Brain } from 'lucide-vue-next';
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
  <div
    v-if="model?.supports_effort || effort !== null"
    class="flex h-[2.625rem] items-center gap-2.5"
    role="group"
    :aria-label="tr('思考强度')"
  >
    <Brain
      class="max-[960px]:size-[19px] shrink-0"
      :size="17"
      :stroke-width="1.7"
      aria-hidden="true"
    />
    <button
      v-if="effort !== null && selected < 0"
      type="button"
      :disabled="saving || disabled"
      class="min-w-0 flex-1 truncate rounded-md px-1 text-sm"
      @click="emit('select', null)"
    >
      {{ tr('档位已失效，使用模型默认') }}
    </button>
    <select
      v-else-if="last > 10 || levels.some((o) => o.label.length > 16)"
      :aria-label="tr('思考强度')"
      data-field="effort"
      class="curio-select h-8 min-w-0 flex-1 pl-2 text-sm"
      :disabled="saving || disabled"
      :value="selected"
      @change="choose(Number(($event.target as HTMLSelectElement).value))"
    >
      <option v-if="selected < 0" disabled :value="-1">{{ tr(label) }}</option>
      <option v-for="(level, i) in levels" :key="level.value" :value="i">{{ tr(level.label) }}</option>
    </select>
    <div
      v-else-if="last > 0"
      class="slider"
      :style="{ '--position': progress * 100 + '%' }"
      :title="tr(label)"
    >
      <div class="scale" aria-hidden="true">
        <span
          v-for="tick in ticks"
          :key="tick"
          :style="{ height: 5 + 12 * tick + 'px' }"
          :class="{ filled: tick < progress }"
        />
      </div>
      <div class="handle" :class="{ pending: index < 0 }" aria-hidden="true">
        <span class="truncate">{{ shortLabel }}</span>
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
    <button
      v-else-if="last === 0 && selected < 0"
      type="button"
      data-field="effort"
      class="truncate rounded-full bg-[var(--bg-subtle)] px-3 py-1 text-xs"
      :disabled="disabled || saving"
      @click="choose(0)"
    >
      {{ tr('选择') }} {{ tr(levels[0].label) }}
    </button>
    <span
      v-else
      class="truncate text-[13px] max-[960px]:text-[15px] text-[var(--text-secondary)]"
      :title="tr(label)"
    >
      {{ shortLabel }}
    </span>
  </div>
</template>

<style scoped>
.slider {
  --handle-width: calc((100% - 4px) / 3);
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
  display: flex;
  align-items: center;
  justify-content: center;
  padding-inline: 5px;
  border-radius: inherit;
  background: var(--bg-surface);
  box-shadow:
    0 1px 4px rgb(0 0 0 / 16%),
    0 0 0 2px var(--track);
  font-size: 13px;
  font-weight: 500;
}
.handle.pending {
  color: var(--text-muted);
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
