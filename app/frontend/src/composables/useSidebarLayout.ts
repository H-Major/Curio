import { computed, inject, onBeforeUnmount, onMounted, provide, ref, type InjectionKey } from 'vue';
import {
  rightSidebarWidthKey,
  sidebarCollapsedKey,
  useDevicePreferences,
} from '@/lib/devicePreferences';
import { compactWidth, mobileLayout } from '@/lib/workspaceLayout';
import { isDesktopWindow } from '@/lib/desktopWindow';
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

const desktopWidthKey = 'curio.desktop.sidebar.width';

// 各设备工作区可能使用不同的 Vue 运行时，共用当前文档上的宽度。
function useLeftSidebarWidth(isolated: boolean) {
  const root = document.documentElement;
  const width = ref(260);
  if (isolated) return { sidebarWidth: width, resize };
  function sync() {
    let raw = root.dataset.curioSidebarWidth;
    if (raw === undefined && isDesktopWindow()) {
      try {
        raw = localStorage.getItem(desktopWidthKey) ?? undefined;
      } catch {
        // 本机存储不可用时仍可在当前窗口调宽。
      }
    }
    width.value = raw?.trim() && Number.isFinite(Number(raw))
      ? clamp(Math.round(Number(raw)), sidebarMin, sidebarMax)
      : 260;
  }
  sync();
  // 桌面壳可能在工作区挂载后才标记窗口。
  const observer = new MutationObserver(sync);
  observer.observe(root, {
    attributeFilter: ['data-curio-desktop', 'data-curio-sidebar-width'],
  });
  onBeforeUnmount(() => observer.disconnect());
  function resize(value: number, persist = false) {
    width.value = clamp(Math.round(value), sidebarMin, sidebarMax);
    if (isolated) return;
    root.dataset.curioSidebarWidth = String(width.value);
    if (persist && isDesktopWindow()) {
      try {
        localStorage.setItem(desktopWidthKey, String(width.value));
      } catch {
        // 保留当前窗口的宽度。
      }
    }
  }
  return { sidebarWidth: width, resize };
}

function createLayout(viewport = useWorkspaceViewport(), isolated = false) {
  const device = useDevicePreferences();
  function storedWidth(key: string) {
    const stored = device.preference(key);
    return stored?.trim() && Number.isFinite(Number(stored)) ? Number(stored) : undefined;
  }
  const preferredCollapsed = ref(device.preference(sidebarCollapsedKey) === 'true');
  const { sidebarWidth, resize } = useLeftSidebarWidth(isolated);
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

export function provideSidebarLayout(viewport?: ReturnType<typeof useWorkspaceViewport>, isolated = false) {
  const layout = createLayout(viewport, isolated);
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
