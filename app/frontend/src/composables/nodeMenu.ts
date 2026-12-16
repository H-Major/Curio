import type { ObjectDirective } from 'vue';

// Route keyboard and touch through the same contextmenu handler as the mouse.
const cleanups = new WeakMap<HTMLElement, () => void>();
export const vNodeMenu: ObjectDirective<HTMLElement> = {
  mounted(el) {
    let timer: ReturnType<typeof setTimeout> | undefined,
      ignoreClick = false;
    const show = (x: number, y: number) =>
      el.dispatchEvent(
        new MouseEvent('contextmenu', { clientX: x, clientY: y, bubbles: true, cancelable: true }),
      );
    const cancel = () => clearTimeout(timer);
    const start = (e: PointerEvent) => {
      ignoreClick = false;
      if (e.pointerType === 'touch')
        timer = setTimeout(() => {
          ignoreClick = true;
          show(e.clientX, e.clientY);
        }, 550);
    };
    const click = (e: Event) => {
      if (ignoreClick) {
        e.preventDefault();
        e.stopImmediatePropagation();
        ignoreClick = false;
      }
    };
    const keyboard = (e: KeyboardEvent) => {
      if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
        e.preventDefault();
        const rect = el.getBoundingClientRect();
        show(rect.left + 20, rect.bottom);
      }
    };
    el.addEventListener('pointerdown', start);
    el.addEventListener('pointerup', cancel);
    el.addEventListener('pointermove', cancel);
    el.addEventListener('pointercancel', cancel);
    el.addEventListener('click', click, true);
    el.addEventListener('keydown', keyboard);
    cleanups.set(el, () => {
      cancel();
      el.removeEventListener('click', click, true);
      el.removeEventListener('keydown', keyboard);
      el.removeEventListener('pointerdown', start);
      el.removeEventListener('pointerup', cancel);
      el.removeEventListener('pointermove', cancel);
      el.removeEventListener('pointercancel', cancel);
    });
  },
  unmounted(el) {
    cleanups.get(el)?.();
    cleanups.delete(el);
  },
};
