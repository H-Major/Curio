import { onBeforeUnmount, onMounted, ref } from 'vue';

/** 输入区在滚动区域之外。只扣除实际占宽的滚动条，覆盖式滚动条不占位。 */
export function useReadingGutter() {
  const scrollContainer = ref<HTMLElement | null>(null);
  const gutter = ref('0px');
  let observer: ResizeObserver | undefined;
  onMounted(() => {
    const el = scrollContainer.value;
    if (!el) return;
    const measure = () => {
      gutter.value = `${Math.max(0, el.offsetWidth - el.clientWidth)}px`;
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    observer = new ResizeObserver(measure);
    observer.observe(el);
  });
  onBeforeUnmount(() => observer?.disconnect());
  return { scrollContainer, gutter };
}
