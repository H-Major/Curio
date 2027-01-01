import { isDesktopWindow } from './desktopWindow';

export const compactWidth = 960;

// 触屏电脑、鼠标和窗口大小都不能单独说明设备类型。iPadOS 桌面站点使用 Mac 标识。
export function isMobileDevice() {
  if (isDesktopWindow()) return false;
  const { userAgent, platform, maxTouchPoints } = navigator;
  return (
    document.documentElement.hasAttribute('data-curio-ios') ||
    /Android|iPhone|iPad|iPod|Mobile|Tablet/i.test(userAgent) ||
    (platform === 'MacIntel' && maxTouchPoints > 1)
  );
}

export function mobileLayout(width: number) {
  return width < compactWidth && isMobileDevice();
}

// 覆盖传送到 body 的浮层。兼容工作区的 Shadow DOM 需要在内部单独标记。
export function installLayoutStyles(...roots: HTMLElement[]) {
  const update = () => {
    const mobile = mobileLayout(window.innerWidth);
    for (const root of roots) root.toggleAttribute('data-mobile-layout', mobile);
  };
  update();
  window.addEventListener('resize', update);
  return () => window.removeEventListener('resize', update);
}
