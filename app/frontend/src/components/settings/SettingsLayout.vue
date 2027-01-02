<script setup lang="ts">
import { isDesktopWindow } from '@/lib/desktopWindow';
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowLeft, ExternalLink, PanelLeft } from 'lucide-vue-next';
import SidebarResizer from '@/components/layout/SidebarResizer.vue';
import { paneMin, sidebarMax, sidebarMin, useSidebarLayout } from '@/composables/useSidebarLayout';
import { useSidebarSwipe } from '@/composables/useSidebarSwipe';

const props = defineProps<{
  page: string;
  title?: string;
  menu?: 'initial' | 'back';
  loading?: boolean;
  alreadyVisible?: boolean;
}>();
const emit = defineEmits<{ back: []; menu: []; reveal: []; dismissMenu: [] }>();
const { sidebarWidth, isMobile, viewportWidth, resize } = useSidebarLayout();
const desktop = isDesktopWindow();
const compactNav = computed(() => !isMobile.value && viewportWidth.value < sidebarMin + paneMin);
const navMax = computed(() =>
  Math.min(sidebarMax, viewportWidth.value - (compactNav.value ? 24 : paneMin)),
);
const navWidth = computed(() => Math.max(0, Math.min(sidebarWidth.value, navMax.value)));
watch(compactNav, (compact) => {
  if (!compact && !isMobile.value && props.menu) emit('dismissMenu');
});
const root = ref<HTMLElement>();
const sidebar = ref<HTMLElement>();
const menuButton = ref<HTMLButtonElement>();
const content = ref<HTMLElement>();
const titleActions = ref<HTMLElement>();

const closing = ref(false);
const { progress, start, composition, cancel } = useSidebarSwipe(
  () => isMobile.value && !closing.value,
  () => false,
  () => viewportWidth.value,
  swipeBack,
  root,
);
const swipeStyle = computed(() =>
  progress.value === null ? undefined : { transform: `translateX(${progress.value * 100}%)` },
);
watch(
  [viewportWidth, () => props.menu],
  () => {
    cancel();
    closing.value = false;
  },
  { flush: 'sync' },
);

async function swipeBack() {
  if (!props.menu) return emit('menu');
  if (props.loading) return emit('back');
  // 等设置整页滑出再返回，过渡中仍由设置隔离工作区。
  closing.value = true;
  await nextTick();
  const animations = root.value?.getAnimations?.() ?? [];
  await Promise.allSettled(animations.map((animation) => animation.finished));
  if (root.value && closing.value) emit('back');
}

function focusContent() {
  const heading = content.value?.querySelector('h2, h3');
  const el = heading instanceof HTMLElement ? heading : content.value;
  if (el) {
    el.tabIndex = -1;
    el.focus({ preventScroll: true });
  }
}
function focusPage() {
  if (!props.menu) return focusContent();
  emit('reveal');
  const nav = sidebar.value;
  const target =
    nav?.querySelector<HTMLElement>('[aria-current="page"]') ?? nav?.querySelector('button');
  target?.focus({ preventScroll: true });
}
watch(() => props.menu, focusPage, { flush: 'post' });
watch(isMobile, () => {
  if (
    sidebar.value?.contains(document.activeElement) ||
    document.activeElement === menuButton.value
  )
    void nextTick(focusContent);
});
watch(
  () => props.page,
  () => {
    cancel();
    if (content.value) content.value.scrollTop = 0;
  },
);

function keydown(event: KeyboardEvent) {
  if (closing.value || event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  const layers = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
  if (layers[layers.length - 1] !== root.value) return;
  if (props.menu && event.key === 'Tab') {
    const buttons = [...(sidebar.value?.querySelectorAll<HTMLElement>('button:enabled, a[href]') ?? [])].filter(
      (b) => b.getClientRects().length,
    );
    const start = buttons[0];
    const end = buttons.at(-1);
    if (start && end && document.activeElement === (event.shiftKey ? start : end)) {
      event.preventDefault();
      (event.shiftKey ? end : start).focus();
    }
  }
  if (event.key === 'Escape') {
    event.preventDefault();
    if (compactNav.value && props.menu) emit('dismissMenu');
    else if (isMobile.value && !props.menu) emit('menu');
    else emit('back');
  }
}
onMounted(() => {
  focusPage();
  window.addEventListener('keydown', keydown);
});
onBeforeUnmount(() => window.removeEventListener('keydown', keydown));
</script>

<template>
  <Teleport :to="machineLayer">
    <Transition name="curio-fade" :css="!isMobile" :appear="!loading && !alreadyVisible">
      <div
        ref="root"
        role="dialog"
        aria-modal="true"
        aria-label="设置"
        data-testid="settings-page"
        class="fixed inset-0 top-[var(--machine-bar-height,0px)] z-[78] flex overflow-clip bg-[var(--bg-canvas)] text-[var(--text-primary)]"
        :class="{ 'mobile-settings': isMobile, dragging: progress !== null, closing }"
        :inert="closing || undefined"
        :style="menu ? swipeStyle : undefined"
        :data-sidebar-swipe="isMobile ? '' : undefined"
        @touchstart.capture.passive="start($event, !!menu)"
        @compositionstart.capture="composition"
        @compositionend.capture="composition"
      >
        <div
          v-if="compactNav && menu"
          class="absolute inset-0 z-10"
          @click="emit('dismissMenu')"
        />
        <aside
          v-show="!compactNav || menu"
          id="settings-sidebar"
          ref="sidebar"
          aria-label="设置导航"
          :inert="(isMobile && !menu) || undefined"
          :style="{ width: isMobile ? '100%' : navWidth + 'px' }"
          class="flex h-full shrink-0 flex-col bg-[var(--bg-sidebar)] p-2"
          :class="isMobile ? 'absolute inset-0' : compactNav ? 'absolute inset-y-0 left-0 z-20 shadow-lg' : 'relative z-20'"
        >
          <button type="button" class="back-button mb-3" @click="emit('back')">
            <ArrowLeft :size="18" :stroke-width="1.75" />返回对话
          </button>
          <slot name="navigation" />
          <a
            v-if="desktop"
            href="/app#curio-open-browser"
            target="_blank"
            rel="noopener noreferrer"
            class="back-button mt-2 shrink-0"
          >
            <ExternalLink :size="17" :stroke-width="1.75" />在浏览器中打开
          </a>
          <slot name="footer" />
          <SidebarResizer
            v-if="!isMobile && !compactNav"
            :width="navWidth"
            :max="navMax"
            @resize="resize"
          />
        </aside>
        <div
          v-if="menu !== 'initial'"
          class="settings-detail relative flex min-w-0 flex-1 flex-col bg-[var(--bg-canvas)]"
          :inert="!!menu || undefined"
          :style="menu ? undefined : swipeStyle"
        >
          <header v-if="isMobile" class="flex shrink-0 items-center justify-between px-2 py-1">
            <button ref="menuButton" type="button" class="back-button" @click="emit('menu')">
              <ArrowLeft :size="18" :stroke-width="1.75" />返回设置菜单
            </button>
            <button type="button" class="back-button" @click="emit('back')">返回对话</button>
          </header>
          <header v-else-if="compactNav" class="flex shrink-0 items-center justify-between px-2">
            <button
              ref="menuButton"
              class="back-button"
              aria-controls="settings-sidebar"
              :aria-expanded="!!menu"
              :disabled="loading"
              @click="emit('menu')"
            >
              <PanelLeft :size="17" />设置分组
            </button>
            <button class="back-button" @click="emit('back')">返回对话</button>
          </header>
          <main
            ref="content"
            tabindex="-1"
            :aria-label="title ?? 'Harness 设置'"
            class="min-h-0 flex-1 overflow-y-auto overscroll-contain outline-none"
            :class="isMobile || compactNav ? 'px-4 pt-4' : 'px-6 pt-12'"
          >
            <div class="settings-column mx-auto w-full max-w-[800px] pb-16">
              <div v-if="title" class="mb-3 flex flex-wrap items-center gap-y-1">
                <h2 class="text-xl font-semibold tracking-tight">{{ title }}</h2>
                <div ref="titleActions" class="ml-3 empty:hidden" />
              </div>
              <slot :title-actions="titleActions" />
            </div>
          </main>
        </div>
        <p
          v-if="loading"
          role="status"
          class="pointer-events-none absolute inset-0 z-20 grid place-items-center text-sm text-[var(--text-secondary)]"
        >
          正在加载设置…
        </p>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.back-button {
  display: flex;
  min-height: 44px;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border-radius: var(--radius-md);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard);
}
.mobile-settings :deep(nav button) {
  min-height: 44px;
  font-size: 16px;
}
aside > .back-button {
  border-radius: 9999px;
}
.back-button:hover {
  background: var(--bg-subtle);
}
.settings-column :deep([tabindex='-1']:focus) {
  outline: none;
}
.settings-column {
  container-type: inline-size;
  overflow-wrap: anywhere;
}
[role='dialog']:not(.mobile-settings) > aside {
  padding-top: calc(8px + var(--window-top, 0px));
}
.settings-detail {
  padding-top: var(--window-top, 0px);
}
.mobile-settings > aside {
  padding-top: calc(8px + env(safe-area-inset-top, 0px));
  padding-bottom: calc(8px + env(safe-area-inset-bottom, 0px));
}
.mobile-settings .settings-detail {
  padding-top: env(safe-area-inset-top, 0px);
}
.mobile-settings,
.mobile-settings > aside :deep(nav),
.mobile-settings main {
  touch-action: pan-y pinch-zoom;
}
.mobile-settings.closing,
.mobile-settings .settings-detail[inert] {
  transform: translateX(100%);
}
.mobile-settings:not(.dragging) > [inert] {
  visibility: hidden;
}
@media (prefers-reduced-motion: no-preference) {
  .mobile-settings:not(.dragging),
  .mobile-settings:not(.dragging) > .settings-detail {
    transition: transform 180ms var(--ease-standard);
  }
  .mobile-settings:not(.dragging) > [inert] {
    transition:
      transform 180ms var(--ease-standard),
      visibility 0s 180ms;
  }
}
</style>
