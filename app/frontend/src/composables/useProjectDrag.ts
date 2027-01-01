import { onBeforeUnmount, ref, watch, type Ref } from 'vue';

interface Drag {
  from: number;
  gap?: number;
  x: number;
  y: number;
}

// Treat each expanded project (including its conversations) as one block.
// Keep the middle of each row free so releasing away from a line cancels.
function insertionGap(pane: HTMLElement, { from, x, y }: Drag) {
  const bounds = pane.getBoundingClientRect();
  if (y < bounds.top || y > bounds.bottom) return;
  const rows = pane.querySelectorAll<HTMLElement>('[data-project-id]');
  let previous: DOMRect | undefined;
  const near = (edge: number) =>
    edge >= bounds.top && edge <= bounds.bottom && Math.abs(y - edge) <= 15;
  for (const [i, row] of rows.entries()) {
    const rect = row.getBoundingClientRect();
    if (x < rect.left || x > rect.right) return;
    const edge = previous ? (previous.bottom + rect.top) / 2 : rect.top;
    if (near(edge)) return i === from || i === from + 1 ? undefined : i;
    previous = rect;
  }
  if (previous && from !== rows.length - 1 && near(previous.bottom)) return rows.length;
}

export function useProjectDrag(
  viewport: Ref<HTMLElement | undefined>,
  listKey: () => string,
  move: (from: number, to: number) => void,
) {
  const drag = ref<Drag>();
  let pending: AbortController | undefined;
  let frame = 0;
  let suppressClick = false;

  function cancel() {
    pending?.abort();
    pending = undefined;
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    drag.value = undefined;
  }
  watch(listKey, cancel);
  onBeforeUnmount(cancel);

  function update() {
    const pane = viewport.value;
    const state = drag.value;
    if (!pane || !state) return;
    state.gap = insertionGap(pane, state);
    const { left, right, top, bottom } = pane.getBoundingClientRect();
    const { x, y } = state;
    if (frame || x < left || x > right || y < top || y > bottom) return;
    const speed = y < top + 24 ? -6 : y > bottom - 24 ? 6 : 0;
    if (
      !speed ||
      (speed < 0 ? !pane.scrollTop : pane.scrollTop + pane.clientHeight >= pane.scrollHeight)
    )
      return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      pane.scrollTop += speed;
      update();
    });
  }

  function start(e: PointerEvent, from: number, enabled: boolean) {
    if (e.button !== 0 || e.isPrimary === false) return;
    cancel();
    suppressClick = false;
    if (!enabled) return;
    // Only the folder reserves touch dragging. Swiping the name still scrolls.
    if (e.pointerType === 'touch' && !(e.target as Element).closest('.project-folder')) return;
    const button = e.currentTarget as HTMLElement;
    pending = new AbortController();
    const options = { signal: pending.signal, capture: true };
    window.addEventListener(
      'pointermove',
      (event) => {
        if (event.pointerId !== e.pointerId) return;
        const { clientX: x, clientY: y } = event;
        if (!drag.value) {
          if (Math.hypot(x - e.clientX, y - e.clientY) < 5) return;
          button.setPointerCapture?.(e.pointerId);
          suppressClick = true;
        }
        drag.value = { from, x, y };
        update();
      },
      options,
    );
    window.addEventListener(
      'pointerup',
      (event) => {
        if (event.pointerId !== e.pointerId) return;
        const state = drag.value;
        const gap = state?.gap;
        cancel();
        if (gap === undefined || !viewport.value) return;
        // Never apply a stale line after a scroll or a final movement outside.
        const released = insertionGap(viewport.value, { from, x: event.clientX, y: event.clientY });
        if (released === gap) move(from, gap > from ? gap - 1 : gap);
      },
      options,
    );
    window.addEventListener('pointercancel', cancel, options);
    window.addEventListener('blur', cancel, { signal: pending.signal });
    window.addEventListener(
      'keydown',
      (event) => {
        if (event.key === 'Escape' && drag.value) {
          event.preventDefault();
          event.stopPropagation();
          cancel();
        }
      },
      options,
    );
    window.addEventListener('contextmenu', cancel, options);
  }
  return {
    drag,
    start,
    update,
    allowClick: (event: MouseEvent) => !suppressClick || event.detail === 0,
  };
}
