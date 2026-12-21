<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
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
    class="flex h-full w-full overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]"
  >
    <!-- 桌面左侧栏 (>= 960px) -->
    <!-- 滑入时整个目标区域均可接住鼠标，滑回时只保留仍可见的部分。 -->
    <div
      v-if="!isMobile"
      data-sidebar-region
      :class="[
        isCollapsed ? 'fixed inset-y-0 left-0 z-40' : 'relative shrink-0',
        { 'pointer-events-none': isCollapsed && phase !== 'open' },
      ]"
      @click="onPreviewClick"
    >
      <aside
        :data-testid="!isCollapsed || visible ? 'desktop-sidebar' : undefined"
        :data-phase="isCollapsed ? phase : 'fixed'"
        :inert="isCollapsed && (!visible || phase === 'dismissed')"
        class="desktop-sidebar relative flex h-full min-w-[240px] flex-col bg-[var(--bg-sidebar)]"
        :class="
          isCollapsed
            ? 'after:pointer-events-none after:absolute after:inset-y-0 after:left-full after:w-[var(--sidebar-fade)] after:bg-linear-to-r after:from-[var(--bg-sidebar)]/70 after:via-[var(--bg-sidebar)]/25 after:to-transparent'
            : 'border-r border-[var(--border-default)]'
        "
        :style="{ width: `${sidebarWidth}px`, '--exit-duration': `${exitDuration}ms` }"
        aria-label="对话树与分支导航"
      >
        <template v-if="!isCollapsed || visible">
          <div
            class="flex h-[var(--workspace-header-height)] shrink-0 items-center gap-2"
            :class="isCollapsed ? 'pr-3 pl-4' : 'justify-between pr-2 pl-4'"
          >
            <Button
              v-if="isCollapsed"
              variant="ghost"
              size="icon"
              class="size-9"
              data-sidebar-pin
              title="固定侧栏"
              aria-label="固定侧栏"
              @click.stop="expandSidebar"
            >
              <Pin :size="18" :stroke-width="1.75" aria-hidden="true" />
            </Button>
            <BrandBadge />
            <button
              v-if="!isCollapsed"
              type="button"
              class="inline-flex size-9 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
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
          aria-label="对话树与分支导航抽屉"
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

<style scoped>
.desktop-sidebar[data-phase='hidden'] {
  visibility: hidden;
}

.desktop-sidebar:not([data-phase='fixed']) {
  --sidebar-fade: 1rem;
  /* 收起时将右侧渐变一同移出视口。 */
  transform: translateX(calc(-100% - var(--sidebar-fade)));
}

.desktop-sidebar:is([data-phase='open'], [data-phase='leaving'], [data-phase='dismissed']) {
  transition: transform var(--exit-duration) cubic-bezier(0.2, 0, 0, 1);
}

.desktop-sidebar[data-phase='open'] {
  transform: translateX(0);
  transition-duration: 180ms;
}

.desktop-sidebar[data-phase='leaving'] {
  pointer-events: auto;
}

.desktop-sidebar:not([data-phase='fixed']) :deep(.branch-tree) {
  overscroll-behavior: contain;
}

@media (prefers-reduced-motion: reduce) {
  .desktop-sidebar[data-phase] {
    transition: none;
  }
}
</style>
