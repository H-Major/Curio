<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import AllDevicesIcon from '@/remote/AllDevicesIcon.vue';
import ConnectionDot from '@/remote/ConnectionDot.vue';
import { type ConnectionLight, useControls, useLayer } from '@/remote/controller';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ChevronDown, Monitor, PanelLeft, PanelLeftClose, Pin } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useDrawerTransition } from '@/composables/useDrawerTransition';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import SidebarResizer from './SidebarResizer.vue';
import { useSidebarPreview } from '@/composables/useSidebarPreview';
import { sidebarBlocked, useSidebarSwipe } from '@/composables/useSidebarSwipe';
import BrandBadge from './BrandBadge.vue';
import { sidebarCollapsedKey, useDevicePreferences } from '@/lib/devicePreferences';

const remote = useControls();
const machineButton = ref<HTMLButtonElement>();
const allDevices = remote?.directory?.enabled;
// The shell and workspace may run different Vue runtimes.
const connection = ref<ConnectionLight>();
const stopConnection = remote?.watchConnection?.((value) => (connection.value = value));
onBeforeUnmount(() => stopConnection?.());
const machineLayer = useLayer();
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

const layout = useSidebarLayout();
const { preferredCollapsed, compactDesktop, isMobile, drawerSize, resize } = layout;
// 窄窗点开时沿用桌面侧栏及菜单，临时覆盖正文，不写入固定偏好。
const overlayOpen = computed(() => compactDesktop.value && props.mobileDrawerOpen);
const isCollapsed = computed(() => layout.isCollapsed.value && !overlayOpen.value);
const sidebarWidth = computed(() =>
  Math.min(layout.sidebarWidth.value, Math.max(0, layout.viewportWidth.value - 24)),
);
const drawer = ref<HTMLElement>();
const main = ref<HTMLElement>();
// Each device owns its sidebar. Only the visible workspace positions the shared tabs.
// Measuring the main column also follows the collapse transition and compact layout.
let observeColumn: ResizeObserver | undefined;
onMounted(() => {
  const column = main.value;
  const shell = column?.closest<HTMLElement>('.machine-shell');
  if (!column || !shell || typeof ResizeObserver === 'undefined') return;
  observeColumn = new ResizeObserver(() => {
    if (!document.documentElement.dataset.curioChrome) return;
    const rect = column.getBoundingClientRect();
    if (rect.width) shell.style.setProperty('--machine-strip-start', rect.left + 'px');
  });
  observeColumn.observe(column);
});
onBeforeUnmount(() => observeColumn?.disconnect());

const mountedDrawer = ref(props.mobileDrawerOpen && !compactDesktop.value);
function closeForNavigation() {
  if (!props.mobileDrawerOpen) return;
  leavingForNavigation.value = isMobile.value;
  emit('update:mobileDrawerOpen', false);
}

const { phase, visible, exitDuration, onPreviewClick } = useSidebarPreview(
  () => !props.settingsOpen && !mountedDrawer.value && !isMobile.value && isCollapsed.value,
  expandSidebar,
  () => props.mobileDrawerOpen,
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

const { progress, start, composition, cancel } = useSidebarSwipe(
  () =>
    !props.settingsOpen &&
    !compactDesktop.value &&
    !visible.value &&
    !collapsing.value &&
    (isMobile.value || isCollapsed.value),
  () => props.mobileDrawerOpen,
  () => drawerSize.value.travel,
  (open) => setMobileDrawer(open, true),
);

const { drawerPanel, leavingForNavigation } = useDrawerTransition(
  () => !compactDesktop.value && (props.mobileDrawerOpen || progress.value !== null),
  mountedDrawer,
);

// 宽度变化时丢弃旧手势的距离采样。同一布局内保留已打开的抽屉。
watch(drawerSize, cancel, { flush: 'sync' });
watch([isMobile, compactDesktop, () => props.settingsOpen], () => {
  cancel();
  mountedDrawer.value = false;
  if (props.mobileDrawerOpen) emit('update:mobileDrawerOpen', false);
});

function toggleDesktopSidebar() {
  if (compactDesktop.value) return setMobileDrawer(!overlayOpen.value);
  preferredCollapsed.value = !preferredCollapsed.value;
  device.write(sidebarCollapsedKey, String(preferredCollapsed.value));
}

function expandSidebar() {
  if (isMobile.value || compactDesktop.value) {
    setMobileDrawer(true);
  } else {
    preferredCollapsed.value = false;
    device.write(sidebarCollapsedKey, 'false');
  }
}

function closeMobileDrawer() {
  setMobileDrawer(false);
}

function setMobileDrawer(open: boolean, bySwipe = false) {
  cancel();
  emit('update:mobileDrawerOpen', open);
  void nextTick(() => {
    if (props.mobileDrawerOpen !== open || props.settingsOpen) return;
    // 侧滑只把焦点移入可用区域，下一次 Tab 再聚焦按钮并显示轮廓。
    const region = open ? (compactDesktop.value ? desktopSidebar.value : drawer.value) : main.value;
    const target = bySwipe
      ? region
      : region?.querySelector<HTMLElement>(
          open ? 'button' : '[data-sidebar-trigger]:not([inert] *)',
        );
    target?.focus({ preventScroll: true });
  });
}

function handleKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  if (event.key === 'Escape' && props.mobileDrawerOpen && !sidebarBlocked()) {
    event.preventDefault();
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
  closeForNavigation,
});
</script>

<template>
  <div
    :inert="settingsOpen || (mobileDrawerOpen && !compactDesktop) || undefined"
    :style="{ '--sidebar-duration': isCollapsed ? `${exitDuration}ms` : '180ms' }"
    class="workspace-shell flex h-full w-full overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]"
  >
    <div
      v-if="overlayOpen"
      class="absolute inset-0 z-40"
      aria-hidden="true"
      @click="closeMobileDrawer"
    />
    <!-- 滑入时整个目标区域均可接住鼠标，滑回时只保留仍可见的部分。 -->
    <div
      v-if="!isMobile"
      data-sidebar-region
      class="sidebar-slot relative z-40 shrink-0"
      :class="{ 'pointer-events-none': isCollapsed && phase !== 'open' }"
      :style="{ marginRight: isCollapsed || compactDesktop ? `-${sidebarWidth}px` : '0' }"
      @click="onPreviewClick"
    >
      <aside
        ref="desktopSidebar"
        :data-testid="!isCollapsed || visible ? 'desktop-sidebar' : undefined"
        :data-phase="!isCollapsed ? 'fixed' : collapsing && !visible ? 'collapsing' : phase"
        :inert="isCollapsed && (!visible || phase === 'dismissed')"
        :data-temporary="visible || overlayOpen || undefined"
        class="desktop-sidebar relative flex h-full min-w-0 flex-col bg-[var(--bg-sidebar)]"
        :class="
          visible || overlayOpen
            ? 'after:pointer-events-none after:absolute after:inset-y-0 after:left-full after:w-[var(--sidebar-fade)] after:bg-linear-to-r after:from-[var(--bg-sidebar)]/70 after:via-[var(--bg-sidebar)]/25 after:to-transparent'
            : undefined
        "
        :style="{ width: `${sidebarWidth}px` }"
        aria-label="对话导航"
      >
        <template v-if="!isCollapsed || visible || collapsing">
          <div
            class="relative flex h-[var(--workspace-header-height)] shrink-0 items-center pr-2 pl-[var(--sidebar-content-inset)]"
          >
            <Button
              v-if="visible"
              variant="ghost"
              size="workspaceIcon"
              class="absolute left-4"
              data-sidebar-pin
              :title="compactDesktop ? '保持侧栏展开' : '固定侧栏'"
              :aria-label="compactDesktop ? '保持侧栏展开' : '固定侧栏'"
              @click.stop="expandSidebar"
            >
              <Pin :size="18" :stroke-width="1.75" aria-hidden="true" />
            </Button>
            <button
              v-if="remote"
              ref="machineButton"
              type="button"
              aria-label="切换电脑"
              title="切换电脑"
              :aria-expanded="remote.pickerOpen?.(machineButton) ?? false"
              class="sidebar-brand -ml-2 inline-flex h-9 shrink-0 items-center gap-0.5 rounded-[var(--workspace-control-radius)] px-2 hover:bg-[var(--bg-subtle)] pointer-coarse:h-10"
              :class="{ 'translate-x-13': visible }"
              @click.stop="remote.picker($event)"
            >
              <BrandBadge class="mr-1.5" aria-hidden="true" />
              <Monitor class="machine-picker-icon" :size="16" aria-hidden="true" />
              <ChevronDown :size="13" aria-hidden="true" />
            </button>
            <BrandBadge v-else class="sidebar-brand" :class="{ 'translate-x-9': visible }" />
            <button
              v-if="!visible"
              type="button"
              class="absolute right-2 inline-flex size-9 shrink-0 items-center justify-center rounded-[var(--workspace-control-radius)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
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

          <!-- 调宽热区从分割线向右延伸，避免盖住列表滚动条。 -->
          <SidebarResizer
            v-if="!isCollapsed && !settingsOpen && !compactDesktop"
            class="translate-x-full"
            :width="sidebarWidth"
            @resize="resize"
          />
        </template>
      </aside>
    </div>

    <!-- 窄屏点按和两种布局的触摸侧滑共用抽屉，宽屏侧滑不改变固定偏好。 -->
    <Teleport :to="machineLayer">
      <div
        v-if="mountedDrawer"
        ref="drawer"
        data-sidebar-drawer
        role="dialog"
        tabindex="-1"
        aria-label="对话导航"
        :aria-modal="mobileDrawerOpen || undefined"
        :inert="!mobileDrawerOpen || undefined"
        class="sidebar-drawer fixed inset-0 z-40 flex outline-none"
        :class="{ dragging: progress !== null, mobile: isMobile }"
        :style="{
          '--reveal': progress ?? (mobileDrawerOpen ? 1 : 0),
          '--drawer-motion': leavingForNavigation
            ? 'var(--drawer-navigation-motion)'
            : (mobileDrawerOpen ? '180ms' : '150ms') + ' var(--ease-standard)',
        }"
        @touchstart.capture.passive="start"
      >
        <div
          class="drawer-backdrop absolute inset-0 bg-[var(--overlay-backdrop)]"
          aria-hidden="true"
          @click="closeMobileDrawer"
        />
        <aside
          ref="drawerPanel"
          class="relative z-10 flex h-full shrink-0 flex-col bg-[var(--bg-sidebar)]"
          :style="{ width: drawerSize.width + 'px', '--drawer-fade': drawerSize.fade + 'px' }"
          aria-label="对话导航抽屉"
        >
          <div
            class="flex h-[var(--workspace-header-height)] shrink-0 items-center justify-between pr-2 pl-[var(--sidebar-content-inset)]"
          >
            <button
              v-if="remote"
              type="button"
              :aria-label="allDevices ? '切换电脑，当前为全部设备' : '切换电脑，当前为' + remote.name() + (connection ? '，' + connection : '')"
              :title="allDevices ? tr('全部设备') : remote.name()"
              class="mr-auto flex h-11 min-w-0 items-center gap-2 rounded-[var(--workspace-control-radius)] pr-2 text-base font-medium hover:bg-[var(--bg-subtle)]"
              @click.stop="remote.picker($event, closeMobileDrawer)"
            >
              <ConnectionDot v-if="connection && !allDevices" :state="connection" />
              <component :is="allDevices ? AllDevicesIcon : Monitor" class="shrink-0" :size="19" />
              <span class="truncate">{{ allDevices ? tr('全部设备') : remote.name() }}</span>
              <ChevronDown class="shrink-0 text-[var(--text-secondary)]" :size="15" />
            </button>
            <BrandBadge v-else />
            <button
              type="button"
              class="inline-flex size-9 shrink-0 items-center justify-center rounded-[var(--workspace-control-radius)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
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
      ref="main"
      :inert="overlayOpen || undefined"
      tabindex="-1"
      class="flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-canvas)] outline-none"
      :class="{ 'mobile-workspace': isMobile, 'sidebar-collapsing': collapsing }"
      @touchstart.capture.passive="start"
      @compositionstart.capture="composition"
      @compositionend.capture="composition"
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
.sidebar-drawer {
  height: var(--standalone-viewport-height, auto);
  -webkit-touch-callout: none;
  -webkit-user-select: none;
  user-select: none;
  /* 列表内部的横滚仍由其自身的滚动容器处理。 */
  touch-action: pan-y pinch-zoom;
}

.drawer-backdrop {
  opacity: var(--reveal);
}

.sidebar-drawer > aside {
  --hidden-x: calc(-100% - var(--drawer-fade));
  transform: translateX(calc((1 - var(--reveal)) * var(--hidden-x)));
  padding-block: var(--workspace-top-inset) env(safe-area-inset-bottom, 0px);
  padding-left: env(safe-area-inset-left, 0px);
}

.sidebar-drawer.mobile > aside {
  /* 窄屏的底部按钮和列表已在工作区侧栏中计入安全区。 */
  padding-bottom: 0;
}

/* 向内重叠 1 px，避免拖动到小数像素时出现接缝。渐隐区域仍可操作遮罩。 */
.sidebar-drawer > aside::after {
  content: '';
  position: absolute;
  inset-block: 0;
  left: calc(100% - 1px);
  width: calc(var(--drawer-fade) + 1px);
  pointer-events: none;
  background: var(--bg-sidebar);
  mask-image: linear-gradient(to right, black 1px, transparent);
}

@media (prefers-reduced-motion: no-preference) {
  .sidebar-drawer:not(.dragging) > aside {
    transition: transform var(--drawer-motion);
  }

  .sidebar-drawer:not(.dragging) > .drawer-backdrop {
    transition: opacity var(--drawer-motion);
  }

  @starting-style {
    .sidebar-drawer:not(.dragging) > aside {
      transform: translateX(var(--hidden-x));
    }

    .sidebar-drawer:not(.dragging) > .drawer-backdrop {
      opacity: 0;
    }
  }
}

/* 横竖屏共用同一段顶部留白，保留完整操作区，正文从顶栏下方开始。 */
main :deep(.workspace-header) {
  height: calc(var(--workspace-header-height) + var(--workspace-top-inset));
  padding-top: var(--workspace-top-inset);
}

.mobile-workspace {
  padding-inline: env(safe-area-inset-left, 0px) env(safe-area-inset-right, 0px);
}

.mobile-workspace :deep(.workspace-header) {
  position: sticky;
  top: 0;
  z-index: 10;
  background-color: var(--bg-canvas);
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
  padding-top: var(--workspace-top-inset);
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

/* 显示器主体偏上，单独校正图标与 Curio 字标的视觉对齐。 */
.machine-picker-icon {
  translate: 0 1px;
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
  .sidebar-collapsing :deep([data-sidebar-trigger]),
  .sidebar-brand + button {
    animation: sidebar-button-in var(--sidebar-duration);
  }
}

@keyframes sidebar-button-in {
  0%,
  40% {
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
