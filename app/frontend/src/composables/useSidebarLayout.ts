import { computed, inject, onBeforeUnmount, onMounted, provide, ref, type InjectionKey } from 'vue';
import {
  rightSidebarWidthKey,
  sidebarCollapsedKey,
  sidebarWidthKey,
  useDevicePreferences,
} from '@/lib/devicePreferences';
import { compactWidth, mobileLayout } from '@/lib/workspaceLayout';
import { clamp } from '@/lib/utils';

export const sidebarMin = 240;
export const sidebarMax = 420;
export const paneMin = 320;

const key: InjectionKey<ReturnType<typeof createLayout>> = Symbol('sidebarLayout');

export function useWorkspaceViewport() {
  const viewportWidth = ref(typeof window === 'undefined' ? compactWidth : window.innerWidth);
  const isMobile = computed(() => mobileLayout(viewportWidth.value));
  const refresh = () => {
    viewportWidth.value = window.innerWidth;
  };
  onMounted(() => window.addEventListener('resize', refresh));
  onBeforeUnmount(() => window.removeEventListener('resize', refresh));
  return { viewportWidth, isMobile };
}

function createLayout(viewport = useWorkspaceViewport()) {
  const device = useDevicePreferences();
  function storedWidth(key: string) {
    const stored = device.preference(key);
    return stored?.trim() && Number.isFinite(Number(stored)) ? Number(stored) : undefined;
  }
  const preferredCollapsed = ref(device.preference(sidebarCollapsedKey) === 'true');
  const sidebarWidth = ref(clamp(storedWidth(sidebarWidthKey) ?? 260, sidebarMin, sidebarMax));
  const preferredRight = ref(storedWidth(rightSidebarWidthKey));
  const { viewportWidth, isMobile } = viewport;
  const compactDesktop = computed(() => !isMobile.value && viewportWidth.value < compactWidth);
  const isCollapsed = computed(() => compactDesktop.value || preferredCollapsed.value);
  // 只按常驻左栏的占位计算，不让临时预览或窗口变窄覆盖用户调过的宽度。
  const available = computed(
    () => viewportWidth.value - (isCollapsed.value ? 0 : sidebarWidth.value),
  );
  const overlayRight = computed(() => !isMobile.value && available.value < sidebarMin + paneMin);
  const rightMax = computed(() => Math.max(sidebarMin, available.value - paneMin));
  function rightWidth(development: boolean) {
    const initial = development ? clamp(Math.round(available.value * 0.4), 296, 680) : 296;
    return clamp(preferredRight.value ?? initial, sidebarMin, rightMax.value);
  }
  function resizeRight(value: number, persist = false) {
    preferredRight.value = clamp(Math.round(value), sidebarMin, rightMax.value);
    if (persist) device.write(rightSidebarWidthKey, String(preferredRight.value));
  }
  const drawerSize = computed(() => {
    const w = viewportWidth.value;
    // 手机留出遮罩，平板放缓增宽。渐隐带在按钮外侧，收起时也要完整滑出。
    const width = Math.round(Math.min(w * 0.84, 240 + w * 0.3, 560));
    const fade = Math.round(clamp(w * 0.04, 12, 32));
    return { width, fade, travel: width + fade };
  });
  function resize(value: number, persist = false) {
    sidebarWidth.value = clamp(Math.round(value), sidebarMin, sidebarMax);
    if (persist) device.write(sidebarWidthKey, String(sidebarWidth.value));
  }
  return {
    sidebarWidth,
    isCollapsed,
    preferredCollapsed,
    compactDesktop,
    overlayRight,
    isMobile,
    viewportWidth,
    drawerSize,
    resize,
    rightWidth,
    rightMax,
    resizeRight,
  };
}

export function provideSidebarLayout(viewport?: ReturnType<typeof useWorkspaceViewport>) {
  const layout = createLayout(viewport);
  provide(key, layout);
  return layout;
}

// 介绍页也复用设备标题，只需布局信息，不读取账号偏好。
export function useLayoutViewport() {
  return inject(key, null) ?? useWorkspaceViewport();
}

export function useSidebarLayout() {
  const layout = inject(key, createLayout, true);
  provide(key, layout);
  return layout;
}
