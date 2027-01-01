<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from 'vue';
import type { Machine } from '@/remote/deviceDirectory';
import type { Activity } from '@/remote/scope';
import StatusLight from '@/remote/StatusLight.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { useLayoutViewport } from '@/composables/useSidebarLayout';
const props = defineProps<{
  title: string;
  machine: Machine;
  activity?: Partial<Activity>;
  hideStatus?: boolean;
  mutedHost?: boolean;
}>();
const { isMobile } = useLayoutViewport();
const connection = computed(() => (props.machine.id ? props.machine.light : undefined));
const description = computed(() =>
  [props.title, props.machine.name, connection.value].filter(Boolean).join(' · '),
);
const pair = ref<HTMLElement>();
let observer: ResizeObserver | undefined;
onMounted(() => {
  if (typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(() => {
    for (const box of pair.value?.children ?? []) {
      box.classList.toggle('fade', box.scrollWidth > box.clientWidth);
    }
  });
  for (const box of pair.value?.children ?? []) {
    observer.observe(box);
    if (box.firstElementChild) observer.observe(box.firstElementChild);
  }
});
onBeforeUnmount(() => observer?.disconnect());
</script>
<template>
  <Tooltip
    :text="description"
    :disabled="isMobile"
    position="right"
    anchor-selector=".sidebar-row"
    class="min-w-0 flex-1"
  >
    <span ref="pair" class="pair" :title="isMobile ? undefined : description">
      <span
        ><bdi>{{ title }}</bdi></span
      >
      <span class="host" :class="{ 'host-muted': mutedHost }"
        ><bdi>{{ machine.name }}</bdi></span
      >
    </span>
  </Tooltip>
  <StatusLight v-if="!hideStatus" :state="connection" :activity="activity" />
</template>
<style scoped>
.pair {
  display: grid;
  width: 100%;
  min-width: 0;
  grid-template-columns: repeat(2, minmax(0, max-content));
  justify-content: space-between;
  gap: 8px;
  white-space: nowrap;
}
.pair > span {
  overflow: hidden;
}
.host {
  color: var(--text-secondary);
  font-weight: 400;
  font-size: calc(1em - 1px);
}
.host-muted {
  color: var(--text-muted);
}
bdi {
  display: block;
  width: max-content;
}
.host bdi {
  margin-left: auto;
}
.fade {
  mask-image: linear-gradient(to left, transparent, black min(16px, 50%));
}
.host.fade {
  direction: rtl;
  mask-image: linear-gradient(to right, transparent, black min(16px, 50%));
}
</style>
