import { computed, inject, onBeforeUnmount, onMounted, provide, ref, type InjectionKey } from 'vue';
import { sidebarWidthKey, useDevicePreferences } from '@/lib/devicePreferences';
import { clamp } from '@/lib/utils';

export const sidebarMin = 240;
export const sidebarMax = 420;

const key: InjectionKey<ReturnType<typeof createLayout>> = Symbol('sidebarLayout');

function createLayout() {
  const device = useDevicePreferences();
  const stored = device.preference(sidebarWidthKey);
  const sidebarWidth = ref(
    stored?.trim() && Number.isFinite(Number(stored))
      ? clamp(Number(stored), sidebarMin, sidebarMax)
      : 260,
  );
  const viewportWidth = ref(typeof window === 'undefined' ? 960 : window.innerWidth);
  const isMobile = computed(() => viewportWidth.value < 960);
  const drawerSize = computed(() => {
    const w = viewportWidth.value;
    // 手机留出遮罩，平板放缓增宽。渐隐带在按钮外侧，收起时也要完整滑出。
    const width = Math.round(Math.min(w * 0.84, 240 + w * 0.3, 560));
    const fade = Math.round(clamp(w * 0.04, 12, 32));
    return { width, fade, travel: width + fade };
  });
  const refresh = () => {
    viewportWidth.value = window.innerWidth;
  };
  onMounted(() => window.addEventListener('resize', refresh));
  onBeforeUnmount(() => window.removeEventListener('resize', refresh));
  function resize(value: number, persist = false) {
    sidebarWidth.value = clamp(Math.round(value), sidebarMin, sidebarMax);
    if (persist) device.write(sidebarWidthKey, String(sidebarWidth.value));
  }
  return { sidebarWidth, isMobile, viewportWidth, drawerSize, resize };
}

export function provideSidebarLayout() {
  const layout = createLayout();
  provide(key, layout);
  return layout;
}

export function useSidebarLayout() {
  const layout = inject(key, createLayout, true);
  provide(key, layout);
  return layout;
}
