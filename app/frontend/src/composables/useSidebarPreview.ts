import { computed, provide, ref, watch, type InjectionKey, type Ref } from 'vue';

const REGION = '[data-sidebar-region]';
const TRIGGER = '[data-sidebar-trigger]';
const OVERLAY = '[aria-modal="true"], .curio-panorama-grid';
const EDGE_WIDTH = 4;
const LEAVE_DELAY = 100;
const EXIT_DURATION = 150;

export const sidebarPreviewKey: InjectionKey<{
  visible: Readonly<Ref<boolean>>;
  drawerOpen: () => boolean;
  hover: (event: PointerEvent) => void;
  leaveTrigger: () => void;
}> = Symbol('sidebarPreview');

function inside(target: EventTarget | null) {
  return target instanceof Element && !!target.closest(REGION);
}

/** 临时展开只在桌面侧栏收起时有效。路由切换不会重置它，也不写入偏好。 */
export function useSidebarPreview(
  enabled: () => boolean,
  pin: () => void,
  drawerOpen: () => boolean,
) {
  const phase = ref<'hidden' | 'open' | 'leaving' | 'dismissed'>('hidden');
  const visible = computed(() => phase.value !== 'hidden');
  let pointerInside = false;
  let pressed = false;
  let keyboard = false;
  let waitForExit = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function clearTimer() {
    clearTimeout(timer);
    timer = undefined;
  }

  function reset() {
    clearTimer();
    phase.value = 'hidden';
    pointerInside = pressed = keyboard = false;
  }

  function hide(manual = false) {
    clearTimer();
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      reset();
      return;
    }
    phase.value = manual ? 'dismissed' : 'leaving';
    timer = setTimeout(reset, EXIT_DURATION);
  }

  function dismiss() {
    waitForExit = !!document.querySelector(`${TRIGGER}:hover, [data-sidebar-pin]:hover`);
    if (inside(document.activeElement)) {
      document.querySelector<HTMLElement>(TRIGGER)?.focus({ preventScroll: true });
    }
    hide(true);
  }

  // 滑入时，品牌行会先经过原按钮。快速点击原位置也应固定，无需悬浮按钮。
  function onPreviewClick(event: MouseEvent) {
    if (phase.value !== 'open' || !event.detail) return;
    const rect = document.querySelector(TRIGGER)?.getBoundingClientRect();
    if (
      rect &&
      event.clientX >= rect.left &&
      event.clientX < rect.right &&
      event.clientY >= rect.top &&
      event.clientY < rect.bottom
    )
      pin();
  }

  function hover(event: PointerEvent) {
    if (event.pointerType !== 'mouse' || event.buttons || waitForExit || !enabled()) return;
    if (phase.value === 'open' && pointerInside) return;
    if (document.querySelector(OVERLAY)) return;
    pointerInside = true;
    clearTimer();
    phase.value = 'open';
  }

  function update() {
    if (phase.value === 'hidden' || phase.value === 'dismissed') return;
    if (pointerInside || pressed || (keyboard && inside(document.activeElement))) {
      clearTimer();
      phase.value = 'open';
    } else if (phase.value === 'open' && timer === undefined) {
      timer = setTimeout(() => hide(), LEAVE_DELAY);
    }
  }

  // 只将本侧栏、入口及其传送到 body 的节点菜单视为连续的操作区。
  function onOver(event: PointerEvent) {
    if (event.pointerType !== 'mouse') return;
    pointerInside = inside(event.target);
    update();
  }

  function onLeave(event: PointerEvent) {
    if (event.pointerType !== 'mouse') return;
    if (event.target instanceof Element && !event.target.matches(REGION)) return;
    pointerInside = inside(event.relatedTarget);
    update();
  }

  function onPress(event: PointerEvent) {
    keyboard = false;
    pressed = inside(event.target);
    update();
  }

  function onRelease(event: PointerEvent) {
    if (!pressed) return;
    pressed = false;
    pointerInside = inside(
      document.elementFromPoint?.(event.clientX, event.clientY) ?? event.target,
    );
    update();
  }

  function onKey(event: KeyboardEvent) {
    if (
      phase.value !== 'open' ||
      event.defaultPrevented ||
      event.isComposing ||
      event.keyCode === 229
    )
      return;
    if (event.key === 'Escape') {
      if (document.querySelector('[aria-modal="true"], [role="menu"]')) return;
      event.preventDefault();
      event.stopPropagation();
      dismiss();
      return;
    }
    if (inside(event.target) || event.key === 'Tab') keyboard = true;
    update();
  }

  provide(sidebarPreviewKey, {
    visible,
    drawerOpen,
    hover,
    leaveTrigger: () => {
      waitForExit = false;
    },
  });

  watch(
    enabled,
    (active, _, cleanup) => {
      waitForExit = false;
      reset();
      if (!active) return;

      // 仅在鼠标进入左缘时触发。Esc 后留在边缘、拖选结束或布局移动都不会重新打开。
      let atEdge = false;
      function move(event: PointerEvent) {
        if (event.pointerType !== 'mouse') return;
        const entered = event.clientX >= 0 && event.clientX < EDGE_WIDTH;
        if (entered === atEdge) return;
        atEdge = entered;
        if (!entered) {
          if (visible.value) onOver(event);
          return;
        }
        if (!document.querySelector('[role="menu"], [role="listbox"]')) hover(event);
      }
      function leave() {
        atEdge = false;
      }
      const controller = new AbortController();
      const options = { signal: controller.signal, passive: true };
      window.addEventListener('pointermove', move, options);
      document.addEventListener('pointerleave', leave, options);
      cleanup(() => controller.abort());
    },
    { immediate: true, flush: 'sync' },
  );

  // 只在预览期间观察跨层菜单、拖动和焦点。
  watch(visible, (active, _, cleanup) => {
    if (!active) return;
    const controller = new AbortController();
    const options = { capture: true, signal: controller.signal };
    document.addEventListener('pointerover', onOver, options);
    document.addEventListener('pointerleave', onLeave, options);
    document.addEventListener('pointerdown', onPress, options);
    document.addEventListener('pointerup', onRelease, options);
    document.addEventListener('pointercancel', onRelease, options);
    document.addEventListener('focusin', update, options);
    document.addEventListener('focusout', update, options);
    window.addEventListener('keydown', onKey, options);
    window.addEventListener('blur', reset, { signal: controller.signal });
    const observer = new MutationObserver(() => {
      if (document.querySelector(OVERLAY)) reset();
    });
    observer.observe(document.body, { childList: true });
    cleanup(() => {
      clearTimer();
      controller.abort();
      observer.disconnect();
    });
  });

  return { phase, visible, onPreviewClick, exitDuration: EXIT_DURATION };
}
