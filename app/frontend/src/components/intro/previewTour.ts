import { onBeforeUnmount, onMounted, ref, type Ref } from 'vue';

// The tour yields the delay before its next action. Only one timeout is ever
// pending, and scrolling away or hiding the tab suspends the current scene.
export function usePreviewTour(element: Ref<HTMLElement | undefined>, tour: Generator<number>) {
  let visible = false;
  let observer: IntersectionObserver | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function advance() {
    const step = tour.next();
    if (!step.done) timer = setTimeout(advance, step.value);
  }

  function sync() {
    clearTimeout(timer);
    if (visible && !document.hidden) advance();
  }

  onMounted(() => {
    document.addEventListener('visibilitychange', sync);
    if (!element.value || typeof IntersectionObserver === 'undefined') {
      visible = true;
      sync();
      return;
    }
    observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      sync();
    });
    observer.observe(element.value);
  });

  onBeforeUnmount(() => {
    tour.return(undefined);
    observer?.disconnect();
    document.removeEventListener('visibilitychange', sync);
    clearTimeout(timer);
  });
}

export interface TourSelection {
  id: string;
  menu: boolean;
}

// Translate viewport rectangles into workspace percentages. The same targets
// work in a zoomed desktop preview and inside the phone's status bar inset.
export function useTourCursor(stage: Ref<HTMLElement | undefined>, enabled: boolean) {
  const position = ref({ left: '76%', top: '34%', transitionDuration: '0ms' });
  const pressing = ref(false);
  let target = '';
  let fraction = 0.5;
  let resize: ResizeObserver | undefined;

  function place(duration: number) {
    const host = stage.value;
    if (!host || !target) return;
    const element = host.querySelector(target);
    if (!element) return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const rect = element.getBoundingClientRect();
    position.value = {
      left: `${((rect.left - bounds.left + rect.width * fraction) / bounds.width) * 100}%`,
      top: `${((rect.top - bounds.top + rect.height / 2) / bounds.height) * 100}%`,
      transitionDuration: `${duration}ms`,
    };
  }

  onMounted(() => {
    if (!enabled || !stage.value || typeof ResizeObserver === 'undefined') return;
    resize = new ResizeObserver(() => place(0));
    resize.observe(stage.value);
  });
  onBeforeUnmount(() => resize?.disconnect());

  function* move(selector: string, duration = 620, x = 0.5) {
    target = selector;
    fraction = x;
    place(duration);
    yield duration;
  }

  function* click(selector: string, duration = 620, x = 0.5) {
    yield* move(selector, duration, x);
    yield 100;
    pressing.value = true;
    yield 180;
    pressing.value = false;
  }

  return { position, pressing, move, click };
}
