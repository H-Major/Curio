<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import type {
  PanoramaBounds,
  PanoramaLayoutEdge,
  PanoramaLayoutNode,
  PanoramaViewport,
} from '@/engine/panoramaLayout';

const props = defineProps<{
  nodes: PanoramaLayoutNode[];
  edges: PanoramaLayoutEdge[];
  bounds: PanoramaBounds;
  viewport: PanoramaViewport;
  stageWidth: number;
  stageHeight: number;
  currentBranchId: string | null;
  selectedBranchId: string | null;
}>();

const emit = defineEmits<{
  'update:viewport': [vp: PanoramaViewport];
}>();

const MAP_WIDTH = 176;
const MAP_HEIGHT = 112;
const MAP_PADDING = 10;

const svgRef = ref<SVGSVGElement | null>(null);
const isDragging = ref(false);

const worldBox = computed(() => {
  const b = props.bounds;
  const pad = 48;
  const minX = b.width > 0 ? b.minX - pad : 0;
  const minY = b.height > 0 ? b.minY - pad : 0;
  const width = Math.max(240, b.width + pad * 2);
  const height = Math.max(140, b.height + pad * 2);
  return { minX, minY, width, height };
});

const mapScale = computed(() => {
  const availW = MAP_WIDTH - MAP_PADDING * 2;
  const availH = MAP_HEIGHT - MAP_PADDING * 2;
  return Math.min(availW / worldBox.value.width, availH / worldBox.value.height);
});

const mapOffset = computed(() => {
  const drawW = worldBox.value.width * mapScale.value;
  const drawH = worldBox.value.height * mapScale.value;
  return {
    x: (MAP_WIDTH - drawW) / 2 - worldBox.value.minX * mapScale.value,
    y: (MAP_HEIGHT - drawH) / 2 - worldBox.value.minY * mapScale.value,
  };
});

function toMapX(wx: number): number {
  return wx * mapScale.value + mapOffset.value.x;
}

function toMapY(wy: number): number {
  return wy * mapScale.value + mapOffset.value.y;
}

const viewportRect = computed(() => {
  if (props.stageWidth <= 0 || props.stageHeight <= 0) {
    return { x: 0, y: 0, width: 0, height: 0 };
  }
  const worldLeft = -props.viewport.x / props.viewport.scale;
  const worldTop = -props.viewport.y / props.viewport.scale;
  const worldW = props.stageWidth / props.viewport.scale;
  const worldH = props.stageHeight / props.viewport.scale;

  const rawX = toMapX(worldLeft);
  const rawY = toMapY(worldTop);
  const rawW = Math.max(12, worldW * mapScale.value);
  const rawH = Math.max(10, worldH * mapScale.value);

  const left = Math.max(2, Math.min(MAP_WIDTH - 14, rawX));
  const top = Math.max(2, Math.min(MAP_HEIGHT - 12, rawY));
  const right = Math.min(MAP_WIDTH - 2, Math.max(left + 12, rawX + rawW));
  const bottom = Math.min(MAP_HEIGHT - 2, Math.max(top + 10, rawY + rawH));

  return {
    x: left,
    y: top,
    width: right - left,
    height: bottom - top,
  };
});

function panToClientPoint(clientX: number, clientY: number) {
  const el = svgRef.value;
  if (!el || props.stageWidth <= 0 || props.stageHeight <= 0) return;
  const rect = el.getBoundingClientRect();
  const mx = clientX - rect.left;
  const my = clientY - rect.top;
  const worldX = (mx - mapOffset.value.x) / mapScale.value;
  const worldY = (my - mapOffset.value.y) / mapScale.value;

  emit('update:viewport', {
    x: Math.round(props.stageWidth / 2 - worldX * props.viewport.scale),
    y: Math.round(props.stageHeight / 2 - worldY * props.viewport.scale),
    scale: props.viewport.scale,
  });
}

function onMouseDown(event: MouseEvent) {
  if (event.button !== 0) return;
  event.preventDefault();
  event.stopPropagation();
  isDragging.value = true;
  panToClientPoint(event.clientX, event.clientY);
}

function onMouseMove(event: MouseEvent) {
  if (!isDragging.value) return;
  panToClientPoint(event.clientX, event.clientY);
}

function onMouseUp() {
  isDragging.value = false;
}

onMounted(() => {
  window.addEventListener('mousemove', onMouseMove);
  window.addEventListener('mouseup', onMouseUp);
});

onBeforeUnmount(() => {
  window.removeEventListener('mousemove', onMouseMove);
  window.removeEventListener('mouseup', onMouseUp);
});
</script>

<template>
  <div
    data-testid="panorama-minimap"
    aria-label="全景图缩略小地图"
    class="pointer-events-auto fixed right-4 bottom-4 z-[64] overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)]/92 shadow-[var(--shadow-popover)] backdrop-blur-md select-none"
    @mousedown.stop
    @wheel.stop
  >
    <svg
      ref="svgRef"
      :width="MAP_WIDTH"
      :height="MAP_HEIGHT"
      class="block cursor-crosshair"
      @mousedown="onMouseDown"
    >
      <!-- 缩略连线 -->
      <line
        v-for="edge in edges"
        :key="edge.id"
        :x1="toMapX(edge.startX)"
        :y1="toMapY(edge.startY)"
        :x2="toMapX(edge.endX)"
        :y2="toMapY(edge.endY)"
        stroke="var(--border-default)"
        stroke-width="1"
      />

      <!-- 缩略节点 -->
      <rect
        v-for="item in nodes"
        :key="item.branch.id"
        :x="toMapX(item.x)"
        :y="toMapY(item.y)"
        :width="Math.max(4, item.width * mapScale)"
        :height="Math.max(2.5, item.height * mapScale)"
        rx="1.5"
        :fill="
          item.branch.id === currentBranchId
            ? 'var(--accent-primary)'
            : item.branch.id === selectedBranchId
              ? 'var(--anchor-line)'
              : 'var(--text-muted)'
        "
        :fill-opacity="item.branch.id === currentBranchId ? 1 : 0.65"
      />

      <!-- 当前视口高亮框 -->
      <rect
        v-if="viewportRect.width > 0"
        :x="viewportRect.x"
        :y="viewportRect.y"
        :width="viewportRect.width"
        :height="viewportRect.height"
        rx="3"
        fill="var(--accent-primary-soft)"
        stroke="var(--accent-primary)"
        stroke-width="1.2"
      />
    </svg>
  </div>
</template>
