<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowLeft, Menu } from 'lucide-vue-next';
import SidebarResizer from '@/components/layout/SidebarResizer.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';

const props = defineProps<{ page: string; title?: string }>();
const emit = defineEmits<{ back: []; reveal: [] }>();
const { sidebarWidth, isMobile } = useSidebarLayout();
const root = ref<HTMLElement>();
const sidebar = ref<HTMLElement>();
const menu = ref<HTMLButtonElement>();
const content = ref<HTMLElement>();
const drawer = ref(false);

function focusContent() {
  const heading = content.value?.querySelector('h2, h3');
  const el = heading instanceof HTMLElement ? heading : content.value;
  if (el) {
    el.tabIndex = -1;
    el.focus({ preventScroll: true });
  }
}
async function openDrawer() {
  drawer.value = true;
  await nextTick();
  emit('reveal');
  sidebar.value
    ?.querySelector<HTMLElement>('[aria-current="page"]')
    ?.focus({ preventScroll: true });
}
async function closeDrawer(selected = false) {
  if (!drawer.value) return;
  drawer.value = false;
  await nextTick();
  if (selected) focusContent();
  else menu.value?.focus({ preventScroll: true });
}
watch(isMobile, () => {
  const inNavigation =
    sidebar.value?.contains(document.activeElement) || document.activeElement === menu.value;
  drawer.value = false;
  if (inNavigation) void nextTick(focusContent);
});
watch(
  () => props.page,
  () => {
    if (content.value) content.value.scrollTop = 0;
  },
);

function keydown(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  const layers = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
  if (layers[layers.length - 1] !== root.value) return;
  if (drawer.value && event.key === 'Tab') {
    const buttons = [...(sidebar.value?.querySelectorAll('button') ?? [])].filter(
      (b) => b.getClientRects().length && !b.disabled,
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
    if (drawer.value) void closeDrawer();
    else emit('back');
  }
}
onMounted(() => {
  focusContent();
  window.addEventListener('keydown', keydown);
});
onBeforeUnmount(() => window.removeEventListener('keydown', keydown));
</script>

<template>
  <Teleport to="body">
    <div
      ref="root"
      role="dialog"
      aria-modal="true"
      aria-label="设置"
      data-testid="settings-page"
      class="fixed inset-0 z-[78] flex overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]"
    >
      <Transition name="shade">
        <div
          v-if="drawer"
          class="absolute inset-0 z-10 bg-[var(--overlay-backdrop)]"
          data-testid="settings-backdrop"
          @click="closeDrawer()"
        />
      </Transition>
      <aside
        id="settings-sidebar"
        ref="sidebar"
        aria-label="设置导航"
        :inert="isMobile && !drawer"
        :style="{ width: isMobile ? 'min(280px, 84vw)' : sidebarWidth + 'px' }"
        class="z-20 flex h-full shrink-0 flex-col bg-[var(--bg-sidebar)] p-2"
        :class="
          isMobile
            ? ['settings-drawer absolute inset-y-0 left-0', { 'is-open': drawer }]
            : 'relative border-r'
        "
      >
        <button type="button" class="back-button mb-3" @click="emit('back')">
          <ArrowLeft :size="18" />返回对话
        </button>
        <slot name="navigation" :select="() => closeDrawer(true)" />
        <SidebarResizer v-if="!isMobile" />
      </aside>
      <div class="flex min-w-0 flex-1 flex-col" :inert="drawer">
        <header v-if="isMobile" class="flex shrink-0 items-center gap-1 px-2 py-1">
          <button
            ref="menu"
            type="button"
            aria-label="打开设置分类"
            :aria-expanded="drawer"
            aria-controls="settings-sidebar"
            class="back-button"
            @click="openDrawer"
          >
            <Menu :size="20" />
          </button>
          <button type="button" class="back-button" @click="emit('back')">
            <ArrowLeft :size="18" />返回对话
          </button>
        </header>
        <main
          ref="content"
          tabindex="-1"
          :aria-label="title ?? 'Harness 设置'"
          class="min-h-0 flex-1 overflow-y-auto overscroll-contain outline-none"
          :class="isMobile ? 'px-4 pt-4' : 'px-6 pt-12'"
        >
          <div class="settings-column mx-auto w-full max-w-[800px] pb-16">
            <h2 v-if="title" class="mb-3 text-xl font-semibold tracking-tight">{{ title }}</h2>
            <slot />
          </div>
        </main>
      </div>
    </div>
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
}
.settings-drawer :deep(nav button) {
  min-height: 44px;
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
.settings-drawer {
  transform: translateX(-100%);
  visibility: hidden;
}
.settings-drawer.is-open {
  transform: translateX(0);
  visibility: visible;
}
.shade-enter-from,
.shade-leave-to {
  opacity: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .settings-drawer {
    transition:
      transform 160ms cubic-bezier(0.2, 0, 0, 1),
      visibility 160ms;
  }
  .shade-enter-active,
  .shade-leave-active {
    transition: opacity 160ms;
  }
}
</style>
