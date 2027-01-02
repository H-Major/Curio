<script setup lang="ts">
import { ref } from 'vue';
import { Monitor, Plus, X } from 'lucide-vue-next';
import AllDevicesIcon from './AllDevicesIcon.vue';
import StatusLight from './StatusLight.vue';
import type { Machine } from './deviceDirectory';
import type { Link } from './protocol';
import type { Activity } from './scope';
import { useDisplayText } from '@/lib/displayText';

defineProps<{
  portal?: boolean;
  localName?: string;
  localActivity?: Activity;
  current: string;
  all: boolean;
  tabs: (Machine & { alias?: string; status: string; route?: Link['mode'] })[];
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
const routeLabels = { lan: '局域网', p2p: 'P2P', relay: '中转' };
const element = ref<HTMLElement>();
// A mouse wheel should still reach the last tab when every name is already truncated.
function scrollTabs(event: WheelEvent) {
  const strip = element.value;
  if (!strip || event.ctrlKey || event.deltaX || !event.deltaY) return;
  if (strip.scrollWidth <= strip.clientWidth || !document.documentElement.dataset.curioChrome) return;
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? strip.clientWidth : 1;
  strip.scrollLeft += event.deltaY * unit;
  event.preventDefault();
}
defineExpose({ element });
</script>
<template>
  <nav ref="element" class="machine-strip" role="tablist" aria-label="机器标签" @wheel="scrollTabs">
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
      class="machine-tab local"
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
        :title="[t.alias, t.name, t.status].filter(Boolean).join(' · ')"
        class="machine-tab"
        @click="emit('single', t.id)"
      >
        <span class="max-w-44 truncate">{{ t.alias || t.name }}</span>
        <small v-if="t.route" class="shrink-0 text-[var(--text-muted)]">
          {{ routeLabels[t.route] }}
        </small>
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
/* Keep the scroller itself clear of the native buttons, even at scroll end. */
:root[data-curio-chrome] .machine-strip {
  padding-inline-start: 0;
  border-bottom: 0;
  user-select: none;
  -webkit-user-select: none;
}
/* The first tab is flush with the scrollport, so keep keyboard focus inside. */
:root[data-curio-chrome] .machine-strip button:focus-visible {
  outline-offset: -2px;
}
:root[data-curio-chrome='macos'] .machine-strip {
  margin-inline: max(var(--machine-strip-start, 0px), 84px, var(--traffic-lights-end, 68px) + 12px) 64px;
}
:root[data-curio-chrome='windows'] .machine-strip {
  position: fixed;
  top: 0;
  left: var(--machine-strip-start, 0px);
  width: fit-content;
  max-width: calc(100% - var(--machine-strip-start, 0px) - var(--native-caption-width, 200px));
}
/* A disconnected workspace has no sidebar and may follow a wider one. */
:root[data-curio-chrome]
  .machine-shell:not(:has(> .frame:not([inert]) .workspace-shell))
  .machine-strip {
  --machine-strip-start: 0px;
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
  border-radius: var(--workspace-control-radius);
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

/* Shrink names before scrolling. Keep lights, the close affordance and + intact. */
:root[data-curio-chrome] .machine-strip > .local,
:root[data-curio-chrome] .machine-unit {
  flex-shrink: 1;
  min-width: 116px;
}
:root[data-curio-chrome] .machine-unit .machine-tab {
  flex-shrink: 1;
  min-width: 0;
}
:root[data-curio-chrome] .machine-strip > .machine-tab svg {
  flex-shrink: 0;
}
:root[data-curio-chrome] .machine-strip > .machine-tab:first-child {
  white-space: nowrap;
}
:root[data-curio-chrome] .selected,
:root[data-curio-chrome] .machine-strip > [role='tab'][aria-selected='true'] {
  background: var(--bg-sidebar-selected);
  box-shadow: none;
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
