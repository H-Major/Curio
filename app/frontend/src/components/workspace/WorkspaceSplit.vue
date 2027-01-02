<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useFileNavigationGuard } from '@/composables/useAttachmentDrop';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { prefersReducedMotion } from '@/lib/layerTransition';

useFileNavigationGuard();

const EXPAND_DURATION_MS = 180;
const EXPAND_EASING = 'cubic-bezier(0.2, 0, 0, 1)';

const props = defineProps<{
  class?: string;
}>();

const sidebar = useRightSidebar();
const { isMobile, overlayRight, rightWidth } = useSidebarLayout();
const floating = computed(() => isMobile.value || overlayRight.value);

const row = ref<HTMLElement>();
const middleOuter = ref<HTMLElement>();

const initiallyExpanded = !floating.value && !!sidebar?.coversConversation.value;
const frozenWidth = ref<number | null>(null);
const midHidden = ref(initiallyExpanded);
const midInert = ref(initiallyExpanded);

const middleStyle = computed(() =>
  frozenWidth.value === null ? undefined : { width: `${frozenWidth.value}px` },
);

let widthAnim: Animation | null = null;
let animRun = 0;

function cancelAnim() {
  animRun++;
  const active = widthAnim;
  widthAnim = null;
  active?.cancel();
}

function findPanel(): HTMLElement | null {
  return row.value?.querySelector<HTMLElement>('.right-sidebar-inline') ?? null;
}

function runWidthAnimation(
  aside: HTMLElement | null,
  fromWidth: number,
  toWidth: number,
  onDone: () => void,
) {
  if (
    !aside ||
    prefersReducedMotion() ||
    typeof aside.animate !== 'function' ||
    Math.abs(toWidth - fromWidth) < 1
  ) {
    onDone();
    return;
  }
  const run = animRun;
  const animation = aside.animate([{ width: `${fromWidth}px` }, { width: `${toWidth}px` }], {
    duration: EXPAND_DURATION_MS,
    easing: EXPAND_EASING,
    fill: 'none',
  });
  widthAnim = animation;
  animation.onfinish = () => {
    if (animRun !== run) return;
    widthAnim = null;
    onDone();
  };
}

if (sidebar) {
  watch(
    [() => sidebar.expanded.value, () => sidebar.open.value, floating],
    ([expanded, open, overlay], [wasExpanded, wasOpen, wasOverlay]) => {
      if (overlay) {
        cancelAnim();
        frozenWidth.value = null;
        midHidden.value = false;
        midInert.value = false;
        return;
      }

      if (wasOverlay) {
        cancelAnim();
        const full = open && expanded;
        frozenWidth.value = null;
        midHidden.value = full;
        midInert.value = full;
        return;
      }

      // 全宽态下直接收起右侧栏时，锁定中间内层为整行宽度，随整栏右滑同步从左向右展开。
      if (wasOpen && !open && expanded) {
        cancelAnim();
        const rowWidth = row.value?.getBoundingClientRect().width ?? 0;
        frozenWidth.value = rowWidth > 0 ? Math.round(rowWidth) : null;
        midHidden.value = false;
        midInert.value = false;
        return;
      }

      // 离开途中重新打开右侧栏且仍处于全宽态时，恢复不可交互状态，待后续操作再结算。
      if (!wasOpen && open && expanded) {
        cancelAnim();
        midInert.value = true;
        return;
      }

      if (!open) {
        cancelAnim();
        frozenWidth.value = null;
        midHidden.value = false;
        midInert.value = false;
        return;
      }

      if (expanded === wasExpanded) return;

      const rowWidth = row.value?.getBoundingClientRect().width ?? 0;
      const aside = findPanel();
      const fromWidth = aside?.getBoundingClientRect().width ?? 0;
      const fromMid = middleOuter.value?.getBoundingClientRect().width ?? 0;
      cancelAnim();

      if (expanded) {
        if (frozenWidth.value === null && fromMid > 0) {
          frozenWidth.value = Math.round(fromMid);
        }
        midHidden.value = false;
        midInert.value = true;
        const run = animRun;
        void nextTick(() => {
          if (animRun !== run) return;
          runWidthAnimation(findPanel(), fromWidth, rowWidth, () => {
            midHidden.value = true;
          });
        });
        return;
      }

      const rawTargetRight = rightWidth(!!sidebar.project.value);
      const targetRight = rowWidth > 0 ? Math.min(rawTargetRight, rowWidth) : rawTargetRight;
      const targetMid = rowWidth > 0 ? Math.max(0, Math.round(rowWidth - targetRight)) : null;
      frozenWidth.value = targetMid;
      midHidden.value = false;
      midInert.value = false;
      const run = animRun;
      void nextTick(() => {
        if (animRun !== run) return;
        runWidthAnimation(findPanel(), fromWidth, targetRight, () => {
          frozenWidth.value = null;
        });
      });
    },
    { flush: 'sync' },
  );
}

onBeforeUnmount(cancelAnim);
</script>

<template>
  <div ref="row" class="@container relative flex min-h-0 overflow-hidden" :class="props.class">
    <div ref="middleOuter" class="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--bg-sidebar)]">
      <slot name="header" />
      <div
        data-testid="workspace-middle-pane"
        :inert="midInert || undefined"
        class="relative min-h-0 flex-1 overflow-hidden bg-[var(--bg-canvas)]"
      >
        <div
          class="flex h-full min-h-0 flex-col"
          :class="{ invisible: midHidden }"
          :style="middleStyle"
        >
          <slot />
        </div>
      </div>
    </div>
    <slot name="sidebar" />
  </div>
</template>
