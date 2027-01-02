import { locateControl } from '@/demo/targets';
import { onBeforeUnmount, onMounted, reactive, ref, type Ref } from 'vue';

const defaultTravelMs = 440;

export function useTourPointer(stage: Ref<HTMLElement | undefined>, locate = locateControl) {
  const pointer = reactive({
    target: '',
    pressing: false,
    touching: false,
    travelMs: defaultTravelMs,
    position: { left: '65%', top: '70%' },
  });

  function place() {
    const root = stage.value;
    if (!root || !pointer.target) return;
    const element = locate(root, pointer.target, pointer.touching);
    if (!element) return;
    const box = element.getBoundingClientRect();
    const view = element.ownerDocument.defaultView;
    // When the pointer rides inside the zooming desktop, both already share iframe coordinates.
    if (view?.frameElement?.parentElement === root) {
      pointer.position = {
        // Click the free end of the row so the pulse doesn't cover the imported title.
        left:
          (pointer.target === 'importedChat' ? box.right - 18 : box.left + box.width / 2) + 'px',
        top: box.top + box.height / 2 + 'px',
      };
      return;
    }
    const bounds = root.getBoundingClientRect();
    const frame = view?.frameElement?.getBoundingClientRect();
    const scale = frame && view?.innerWidth ? frame.width / view.innerWidth : 1;
    const rect = frame
      ? new DOMRect(
          frame.left + box.left * scale,
          frame.top + box.top * scale,
          box.width * scale,
          box.height * scale,
        )
      : box;
    // On phones the camera may have panned past the sidebar.
    if (rect.width && (rect.right <= bounds.left || rect.left >= bounds.right)) {
      pointer.target = '';
      return;
    }
    pointer.position = {
      left: rect.left - bounds.left + rect.width * (pointer.target === 'drop' ? 0.22 : 0.5) + 'px',
      top: rect.top - bounds.top + rect.height / 2 + 'px',
    };
  }

  function move(name: string, phone = false, travelMs = defaultTravelMs) {
    pointer.travelMs = travelMs;
    pointer.touching = phone;
    pointer.target = name;
    place();
  }

  function* click(name: string, phone = false, travelMs = defaultTravelMs) {
    move(name, phone, travelMs);
    yield phone ? 180 : travelMs + 40;
    pointer.pressing = true;
    yield 180;
    pointer.pressing = false;
  }

  let observer: ResizeObserver | undefined;
  onMounted(() => {
    if (!stage.value || typeof ResizeObserver === 'undefined') return;
    observer = new ResizeObserver(place);
    observer.observe(stage.value);
  });
  onBeforeUnmount(() => observer?.disconnect());
  return { pointer, place, move, click };
}

export type TourPointer = ReturnType<typeof useTourPointer>['pointer'];

export function playSteps(steps: Generator<number>) {
  let timer: ReturnType<typeof setTimeout>;
  function advance() {
    clearTimeout(timer);
    if (document.hidden) return;
    const step = steps.next();
    if (!step.done) timer = setTimeout(advance, step.value);
  }
  document.addEventListener('visibilitychange', advance);
  advance();
  return () => {
    document.removeEventListener('visibilitychange', advance);
    clearTimeout(timer);
  };
}

// Fit the camera to the featured area while the embedded workspace retains
// its desktop layout and container queries.
export function useCameraWidth(stage: Ref<HTMLElement | undefined>) {
  const width = ref(1024);
  let observer: ResizeObserver | undefined;
  onMounted(() => {
    if (!stage.value || typeof ResizeObserver === 'undefined') return;
    observer = new ResizeObserver(([entry]) => {
      width.value = entry.contentRect.width;
    });
    observer.observe(stage.value);
  });
  onBeforeUnmount(() => observer?.disconnect());
  return width;
}
