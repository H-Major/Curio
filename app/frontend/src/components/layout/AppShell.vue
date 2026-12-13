<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { PanelLeftClose } from 'lucide-vue-next';
import { clamp } from '@/lib/utils';

const MOBILE_BREAKPOINT = 960;
const MIN_WIDTH = 200;
const MAX_WIDTH = 420;
const DEFAULT_WIDTH = 260;
const STORAGE_WIDTH_KEY = 'curiotree.sidebar.width';
const STORAGE_COLLAPSED_KEY = 'curiotree.sidebar.collapsed';

const props = withDefaults(
  defineProps<{
    mobileDrawerOpen?: boolean;
  }>(),
  {
    mobileDrawerOpen: false,
  },
);

const emit = defineEmits<{
  'update:mobileDrawerOpen': [value: boolean];
}>();

function loadInitialWidth(): number {
  if (typeof localStorage === 'undefined') return DEFAULT_WIDTH;
  const raw = Number(localStorage.getItem(STORAGE_WIDTH_KEY));
  return Number.isFinite(raw) ? clamp(raw, MIN_WIDTH, MAX_WIDTH) : DEFAULT_WIDTH;
}

function loadInitialCollapsed(): boolean {
  if (typeof localStorage === 'undefined') return false;
  return localStorage.getItem(STORAGE_COLLAPSED_KEY) === 'true';
}

const sidebarWidth = ref(loadInitialWidth());
const isCollapsed = ref(loadInitialCollapsed());
const isMobile = ref(typeof window !== 'undefined' ? window.innerWidth < MOBILE_BREAKPOINT : false);
const isResizing = ref(false);

function updateViewport() {
  isMobile.value = window.innerWidth < MOBILE_BREAKPOINT;
  if (!isMobile.value && props.mobileDrawerOpen) {
    emit('update:mobileDrawerOpen', false);
  }
}

function toggleDesktopSidebar() {
  isCollapsed.value = !isCollapsed.value;
  localStorage.setItem(STORAGE_COLLAPSED_KEY, String(isCollapsed.value));
}

function expandSidebar() {
  if (isMobile.value) {
    emit('update:mobileDrawerOpen', true);
  } else {
    isCollapsed.value = false;
    localStorage.setItem(STORAGE_COLLAPSED_KEY, 'false');
  }
}

function closeMobileDrawer() {
  emit('update:mobileDrawerOpen', false);
}

function startResize(event: MouseEvent) {
  if (isMobile.value || isCollapsed.value) return;
  event.preventDefault();
  isResizing.value = true;
  document.body.style.cursor = 'col-resize';
  document.body.style.userSelect = 'none';
}

function onMouseMove(event: MouseEvent) {
  if (!isResizing.value) return;
  sidebarWidth.value = clamp(event.clientX, MIN_WIDTH, MAX_WIDTH);
}

function stopResize() {
  if (!isResizing.value) return;
  isResizing.value = false;
  document.body.style.cursor = '';
  document.body.style.userSelect = '';
  localStorage.setItem(STORAGE_WIDTH_KEY, String(sidebarWidth.value));
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && isMobile.value && props.mobileDrawerOpen) {
    closeMobileDrawer();
  }
}

onMounted(() => {
  updateViewport();
  window.addEventListener('resize', updateViewport);
  window.addEventListener('mousemove', onMouseMove);
  window.addEventListener('mouseup', stopResize);
  window.addEventListener('keydown', handleKeydown);
});

onBeforeUnmount(() => {
  window.removeEventListener('resize', updateViewport);
  window.removeEventListener('mousemove', onMouseMove);
  window.removeEventListener('mouseup', stopResize);
  window.removeEventListener('keydown', handleKeydown);
});

defineExpose({
  isMobile,
  isCollapsed,
  expandSidebar,
  toggleDesktopSidebar,
  closeMobileDrawer,
});
</script>

<template>
  <div class="flex h-full w-full overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <!-- 桌面左侧栏 (>= 960px) -->
    <aside
      v-if="!isMobile && !isCollapsed"
      class="relative flex h-full shrink-0 flex-col border-r border-[var(--border-default)] bg-[var(--bg-sidebar)]"
      :style="{ width: `${sidebarWidth}px` }"
      aria-label="学习树与分支导航"
    >
      <div class="flex items-center justify-between px-3 pt-2.5 pb-1">
        <div class="flex items-center gap-2 min-w-0">
          <span
            class="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] text-xs font-bold"
          >
            CT
          </span>
          <span class="truncate text-sm font-semibold tracking-tight text-[var(--text-primary)]">
            CurioTree
          </span>
        </div>
        <button
          type="button"
          class="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          title="收起侧栏"
          aria-label="收起侧栏"
          @click="toggleDesktopSidebar"
        >
          <PanelLeftClose :size="16" :stroke-width="1.75" />
        </button>
      </div>

      <div class="flex min-h-0 flex-1 flex-col">
        <slot name="sidebar" :close-mobile="closeMobileDrawer" />
      </div>

      <!-- 拖拽调宽手柄 (200px ~ 420px) -->
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整侧栏宽度"
        class="group absolute top-0 right-0 z-20 h-full w-1.5 cursor-col-resize transition-colors"
        :class="isResizing ? 'bg-[var(--accent-primary)]/40' : 'hover:bg-[var(--accent-primary)]/25'"
        @mousedown="startResize"
      />
    </aside>

    <!-- 窄屏左侧抽屉 (< 960px) -->
    <Teleport to="body">
      <div v-if="isMobile && mobileDrawerOpen" class="fixed inset-0 z-40 flex">
        <div
          class="fixed inset-0 bg-[var(--overlay-backdrop)] transition-opacity duration-150"
          aria-hidden="true"
          @click="closeMobileDrawer"
        />
        <aside
          class="relative z-10 flex h-full w-[280px] max-w-[84vw] flex-col border-r border-[var(--border-default)] bg-[var(--bg-sidebar)] shadow-[var(--shadow-modal)]"
          aria-label="学习树与分支导航抽屉"
        >
          <div class="flex items-center justify-between px-3 pt-2.5 pb-1">
            <div class="flex items-center gap-2 min-w-0">
              <span
                class="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] text-xs font-bold"
              >
                CT
              </span>
              <span class="truncate text-sm font-semibold tracking-tight text-[var(--text-primary)]">
                CurioTree
              </span>
            </div>
            <button
              type="button"
              class="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
              aria-label="关闭侧栏"
              @click="closeMobileDrawer"
            >
              <PanelLeftClose :size="16" :stroke-width="1.75" />
            </button>
          </div>
          <div class="flex min-h-0 flex-1 flex-col">
            <slot name="sidebar" :close-mobile="closeMobileDrawer" />
          </div>
        </aside>
      </div>
    </Teleport>

    <!-- 右侧主工作区 -->
    <main class="flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-canvas)]">
      <slot
        name="main"
        :is-mobile="isMobile"
        :is-sidebar-collapsed="isCollapsed"
        :open-sidebar="expandSidebar"
      />
    </main>
  </div>
</template>
