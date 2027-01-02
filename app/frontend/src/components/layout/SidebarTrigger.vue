<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, inject } from 'vue';
import { Menu } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { sidebarPreviewKey } from '@/composables/useSidebarPreview';

const tr = useDisplayText();

const props = defineProps<{ mobile: boolean }>();
const preview = inject(sidebarPreviewKey, null);
const temporary = computed(() => !props.mobile && !!preview?.visible.value);
const label = computed(() => (props.mobile ? '打开侧栏' : '展开侧栏'));
const emit = defineEmits<{ click: [] }>();

// iOS 轻触后可能没有合成 click。只接管单指轻触，滑动和多指操作交给浏览器。
let origin: Touch | undefined;
function startTap(event: TouchEvent) {
  origin = props.mobile && event.touches.length === 1 ? event.touches[0] : undefined;
}

function trackTap(event: TouchEvent) {
  const point = event.changedTouches[0];
  if (
    !origin ||
    !point ||
    point.identifier !== origin.identifier ||
    Math.hypot(point.clientX - origin.clientX, point.clientY - origin.clientY) > 10
  )
    origin = undefined;
}

function finishTap(event: TouchEvent) {
  trackTap(event);
  if (!origin) return;
  origin = undefined;
  if (event.defaultPrevented || event.touches.length || !event.cancelable) return;
  event.preventDefault();
  emit('click');
}
</script>

<template>
  <!-- 由真实移动触发，路由或弹窗变化让按钮出现在静止指针下时不展开。 -->
  <Button
    variant="ghost"
    size="workspaceIcon"
    class="text-[var(--text-primary)]"
    data-sidebar-trigger
    data-sidebar-region
    :tabindex="temporary ? -1 : undefined"
    :aria-expanded="temporary || !!preview?.drawerOpen()"
    :aria-label="tr(label)"
    :title="tr(label)"
    @click="emit('click')"
    @touchstart.passive="startTap"
    @touchmove.passive="trackTap"
    @touchcancel="origin = undefined"
    @touchend="finishTap"
    @pointermove="!mobile && preview?.hover($event)"
    @pointerleave="preview?.leaveTrigger()"
  >
    <Menu :size="20" :stroke-width="1.75" />
  </Button>
</template>
