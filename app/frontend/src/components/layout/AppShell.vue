<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { PanelLeft, PanelLeftClose, Pin } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import SidebarResizer from './SidebarResizer.vue';
import { useSidebarPreview } from '@/composables/useSidebarPreview';
import BrandBadge from './BrandBadge.vue';
import { sidebarCollapsedKey, useDevicePreferences } from '@/lib/devicePreferences';

const device = useDevicePreferences();

const props = withDefaults(
  defineProps<{
    mobileDrawerOpen?: boolean;
    settingsOpen?: boolean;
  }>(),
  {
    mobileDrawerOpen: false,
  },
);

const emit = defineEmits<{
  'update:mobileDrawerOpen': [value: boolean];
}>();

function loadInitialCollapsed(): boolean {
  return device.preference(sidebarCollapsedKey) === 'true';
}

const { sidebarWidth, isMobile } = useSidebarLayout();
const isCollapsed = ref(loadInitialCollapsed());
const { phase, visible, exitDuration, onPreviewClick } = useSidebarPreview(
  () => !props.settingsOpen && !isMobile.value && isCollapsed.value,
  expandSidebar,
);

// 手动收起时立即停用交互，等整栏滑出再卸载树和品牌行。
const desktopSidebar = ref<HTMLElement>();
const collapsing = ref(false);
watch(isCollapsed, async (collapsed, _, onCleanup) => {
  if (!collapsed || isMobile.value) return;
  collapsing.value = true;
  let cancelled = false;
  onCleanup(() => {
    cancelled = true;
    collapsing.value = false;
  });
  await nextTick();
  const animations = desktopSidebar.value?.getAnimations?.() ?? [];
  await Promise.allSettled(animations.map((animation) => animation.finished));
  if (!cancelled) collapsing.value = false;
});

watch(isMobile, (mobile) => {
  if (!mobile && props.mobileDrawerOpen) emit('update:mobileDrawerOpen', false);
});

function toggleDesktopSidebar() {
  isCollapsed.value = !isCollapsed.value;
  device.write(sidebarCollapsedKey, String(isCollapsed.value));
}

function expandSidebar() {
  if (isMobile.value) {
    emit('update:mobileDrawerOpen', true);
  } else {
    isCollapsed.value = false;
    device.write(sidebarCollapsedKey, 'false');
  }
}

function closeMobileDrawer() {
  emit('update:mobileDrawerOpen', false);
}

function handleKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || document.querySelector('[role="dialog"][aria-modal="true"]'))
    return;
  if (event.key === 'Escape' && isMobile.value && props.mobileDrawerOpen) {
    closeMobileDrawer();
  }
}

onMounted(() => window.addEventListener('keydown', handleKeydown));
onBeforeUnmount(() => window.removeEventListener('keydown', handleKeydown));

defineExpose({
  isMobile,
  isCollapsed,
  expandSidebar,
  toggleDesktopSidebar,
  closeMobileDrawer,
});
</script>

<template>
  <div
    :inert="settingsOpen"
    :style="{ '--sidebar-duration': isCollapsed ? `${exitDuration}ms` : '180ms' }"
    class="flex h-full w-full overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]"
  >
    <!-- 桌面左侧栏 (>= 960px) -->
    <!-- 滑入时整个目标区域均可接住鼠标，滑回时只保留仍可见的部分。 -->
    <div
      v-if="!isMobile"
      data-sidebar-region
      class="sidebar-slot relative z-40 shrink-0"
      :class="{ 'pointer-events-none': isCollapsed && phase !== 'open' }"
      :style="{ marginRight: isCollapsed ? `-${sidebarWidth}px` : '0' }"
      @click="onPreviewClick"
    >
      <aside
        ref="desktopSidebar"
        :data-testid="!isCollapsed || visible ? 'desktop-sidebar' : undefined"
        :data-phase="!isCollapsed ? 'fixed' : collapsing && !visible ? 'collapsing' : phase"
        :inert="isCollapsed && (!visible || phase === 'dismissed')"
        class="desktop-sidebar relative flex h-full min-w-[240px] flex-col bg-[var(--bg-sidebar)]"
        :class="
          visible
            ? 'after:pointer-events-none after:absolute after:inset-y-0 after:left-full after:w-[var(--sidebar-fade)] after:bg-linear-to-r after:from-[var(--bg-sidebar)]/70 after:via-[var(--bg-sidebar)]/25 after:to-transparent'
            : 'border-r border-[var(--border-default)]'
        "
        :style="{ width: `${sidebarWidth}px` }"
        aria-label="对话导航"
      >
        <template v-if="!isCollapsed || visible || collapsing">
          <div
            class="relative flex h-[var(--workspace-header-height)] shrink-0 items-center pr-2 pl-4"
          >
            <Button
              v-if="visible"
              variant="ghost"
              size="icon"
              class="absolute size-9"
              data-sidebar-pin
              title="固定侧栏"
              aria-label="固定侧栏"
              @click.stop="expandSidebar"
            >
              <Pin :size="18" :stroke-width="1.75" aria-hidden="true" />
            </Button>
            <BrandBadge class="sidebar-brand mr-11" :class="{ 'translate-x-11': visible }" />
            <button
              v-if="!visible"
              type="button"
              class="absolute right-2 inline-flex size-9 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
              title="收起侧栏"
              aria-label="收起侧栏"
              @click="toggleDesktopSidebar"
            >
              <PanelLeft :size="20" :stroke-width="1.75" />
            </button>
          </div>

          <div class="flex min-h-0 flex-1 flex-col">
            <slot name="sidebar" :close-mobile="closeMobileDrawer" />
          </div>

          <SidebarResizer v-if="!isCollapsed && !settingsOpen" />
        </template>
      </aside>
    </div>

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
          aria-label="对话导航抽屉"
        >
          <div class="flex h-[var(--workspace-header-height)] shrink-0 items-center justify-between pr-2 pl-4">
            <BrandBadge />
            <button
              type="button"
              class="inline-flex size-9 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
              aria-label="关闭侧栏"
              @click="closeMobileDrawer"
            >
              <PanelLeftClose :size="18" :stroke-width="1.75" />
            </button>
          </div>
          <div class="flex min-h-0 flex-1 flex-col">
            <slot name="sidebar" :close-mobile="closeMobileDrawer" />
          </div>
        </aside>
      </div>
    </Teleport>

    <!-- 右侧主工作区 -->
    <main
      class="flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-canvas)]"
      :class="{ 'mobile-workspace': isMobile }"
    >
      <slot
        name="main"
        :is-mobile="isMobile"
        :is-sidebar-collapsed="isCollapsed"
        :open-sidebar="expandSidebar"
      />
    </main>
  </div>
</template>

<style scoped>
/* 让 WebKit 识别整行实色顶栏，避免主屏幕网页的状态栏模糊延伸到导航控件。 */
.mobile-workspace :deep(.workspace-header) {
  position: sticky;
  top: 0;
  z-index: 10;
  height: calc(var(--workspace-header-height) + env(safe-area-inset-top, 0px));
  padding-top: env(safe-area-inset-top, 0px);
  background-color: var(--bg-canvas);
}

.mobile-workspace :deep(.workspace-header::after) {
  content: none;
}

/* 吸顶后，分支菜单随顶栏一起叠放在输入框（20）和新会话等待页（30）之间。 */
.mobile-workspace :deep(.workspace-header:has(nav)) {
  z-index: 25;
}

/* 只过渡占位，侧栏本身保持用户设置的宽度，拖动调宽时无需等待。 */
.sidebar-slot {
  transition: margin-right var(--sidebar-duration) var(--ease-standard);
}

.desktop-sidebar {
  --sidebar-fade: 1rem;
  transition: transform var(--sidebar-duration) var(--ease-standard);
}

.desktop-sidebar[data-phase='hidden'] {
  visibility: hidden;
  transition: none;
}

.desktop-sidebar:is([data-phase='hidden'], [data-phase='collapsing']) {
  transform: translateX(-100%);
}

.desktop-sidebar:is([data-phase='leaving'], [data-phase='dismissed']) {
  transform: translateX(calc(-100% - var(--sidebar-fade)));
}

.desktop-sidebar[data-phase='open'] {
  transition-duration: 180ms;
}

.sidebar-brand {
  transition: translate var(--sidebar-duration) var(--ease-standard);
}

/* 桌面入口的增删不应让面包屑或标题瞬移一个按钮的宽度。 */
.sidebar-slot ~ main :deep([data-sidebar-trigger]) {
  position: absolute;
}

.sidebar-slot ~ main :deep(.sidebar-heading) {
  transition: margin-left var(--sidebar-duration) var(--ease-standard);
}

.sidebar-slot ~ main :deep([data-sidebar-trigger] + .sidebar-heading) {
  margin-left: 2.75rem;
}

/* 品牌和标题让出空间后再显出按钮，避免短暂重叠。 */
@media (prefers-reduced-motion: no-preference) {
  .sidebar-slot ~ main :deep([data-sidebar-trigger]),
  .sidebar-brand + button {
    animation: sidebar-button-in var(--sidebar-duration);
  }
}

@keyframes sidebar-button-in {
  0%, 40% {
    opacity: 0;
  }
}

.desktop-sidebar[data-phase='leaving'] {
  pointer-events: auto;
}

.desktop-sidebar:not([data-phase='fixed']) :deep(.branch-tree) {
  overscroll-behavior: contain;
}

@media (prefers-reduced-motion: reduce) {
  .sidebar-slot,
  .sidebar-slot ~ main :deep(.sidebar-heading),
  .sidebar-brand,
  .desktop-sidebar[data-phase] {
    transition: none;
  }
}
</style>
