<script setup lang="ts">
import { ref } from 'vue';
import { Monitor, Plus, X } from 'lucide-vue-next';
import AllDevicesIcon from './AllDevicesIcon.vue';
import StatusLight from './StatusLight.vue';
import type { Machine } from './deviceDirectory';
import type { Activity } from './scope';
import { useDisplayText } from '@/lib/displayText';

defineProps<{
  portal?: boolean;
  localName?: string;
  localActivity?: Activity;
  current: string;
  all: boolean;
  tabs: (Machine & { alias?: string; status: string })[];
}>();
const emit = defineEmits<{
  all: [];
  single: [id: string];
  drag: [index?: number];
  drop: [index: number];
  manage: [index: number];
  hold: [event: PointerEvent, index: number];
  end: [];
  close: [index: number];
  menu: [event: MouseEvent];
}>();
const tr = useDisplayText();
const element = ref<HTMLElement>();
defineExpose({ element });
</script>
<template>
  <nav ref="element" class="machine-strip" role="tablist" aria-label="机器标签">
    <button
      type="button"
      role="tab"
      class="machine-tab"
      :aria-selected="all"
      :aria-controls="current ? 'machine-' + current : 'machine-local'"
      :tabindex="all ? 0 : -1"
      @click="emit('all')"
    >
      <AllDevicesIcon :size="15" />{{ tr('全部设备') }}
    </button>
    <button
      v-if="!portal"
      type="button"
      role="tab"
      class="machine-tab"
      :aria-selected="!current && !all"
      :tabindex="!current && !all ? 0 : -1"
      aria-controls="machine-local"
      :title="localName || '本机'"
      @click="emit('single', '')"
    >
      <Monitor :size="15" />
      <span class="max-w-44 truncate">{{
        localName ? `${tr('本机')} · ${localName}` : '本机'
      }}</span>
      <StatusLight v-if="!all && current" :activity="localActivity" hide-generating />
    </button>
    <div
      v-for="(t, i) in tabs"
      :key="t.id"
      class="machine-unit"
      :class="{ selected: !all && t.id === current }"
      draggable="true"
      @dragstart="emit('drag', i)"
      @dragend="emit('drag')"
      @dragover.prevent
      @drop.prevent="emit('drop', i)"
      @contextmenu.prevent="emit('manage', i)"
      @pointerdown="emit('hold', $event, i)"
      @pointerup="emit('end')"
      @pointermove="emit('end')"
      @pointercancel="emit('end')"
    >
      <button
        type="button"
        role="tab"
        :aria-selected="!all && t.id === current"
        :tabindex="!all && t.id === current ? 0 : -1"
        :aria-controls="'machine-' + t.id"
        :title="t.name + ' · ' + t.status"
        class="machine-tab"
        @click="emit('single', t.id)"
      >
        <span class="max-w-44 truncate">{{ t.alias || t.name }}</span>
        <StatusLight
          :state="t.light"
          :activity="all || t.id === current ? undefined : t.activity"
          hide-generating
        />
      </button>
      <button
        class="tab-close"
        type="button"
        :aria-label="'关闭 ' + t.name"
        @click="emit('close', i)"
      >
        <X :size="14" />
      </button>
    </div>
    <button class="add" type="button" aria-label="添加电脑" @click="emit('menu', $event)">
      <Plus :size="17" />
    </button>
  </nav>
</template>
<style scoped>
.machine-strip {
  height: var(--machine-bar-height);
  padding-top: var(--window-top, 0px);
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
  padding-inline: 8px;
  overflow-x: auto;
  scrollbar-width: none;
  touch-action: pan-x;
  border-bottom: 1px solid var(--border-default);
  background: var(--bg-sidebar);
  z-index: 160;
}
.machine-strip button,
.machine-unit {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  height: 28px;
  gap: 6px;
  font-size: 13px;
  border-radius: 8px;
}
.machine-strip > [role='tab'] {
  padding-inline: 12px;
}
.machine-unit:hover,
.machine-strip > [role='tab']:hover {
  background: var(--bg-subtle);
}
.selected,
.machine-strip > [role='tab'][aria-selected='true'] {
  background: var(--bg-canvas);
  box-shadow: 0 0 0 1px var(--border-default);
}
.machine-unit .machine-tab {
  padding-left: 10px;
}

.tab-close,
.add {
  width: 26px;
}
@media (hover: hover) {
  .machine-unit:not(:hover, :focus-within, .selected) .tab-close {
    opacity: 0;
  }
}
</style>
