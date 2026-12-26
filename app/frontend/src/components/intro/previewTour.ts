import { onBeforeUnmount, onMounted, type Ref } from 'vue';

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
    observer?.disconnect();
    document.removeEventListener('visibilitychange', sync);
    clearTimeout(timer);
  });
}
