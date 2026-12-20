import { inject, onBeforeUnmount, onMounted, provide, ref, type InjectionKey } from 'vue';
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
  const isMobile = ref(typeof window !== 'undefined' && window.innerWidth < 960);
  const refresh = () => {
    isMobile.value = window.innerWidth < 960;
  };
  onMounted(() => window.addEventListener('resize', refresh));
  onBeforeUnmount(() => window.removeEventListener('resize', refresh));
  function resize(value: number, persist = false) {
    sidebarWidth.value = clamp(Math.round(value), sidebarMin, sidebarMax);
    if (persist) device.write(sidebarWidthKey, String(sidebarWidth.value));
  }
  return { sidebarWidth, isMobile, resize };
}

export function provideSidebarLayout() {
  provide(key, createLayout());
}

export function useSidebarLayout() {
  const layout = inject(key, createLayout, true);
  provide(key, layout);
  return layout;
}
