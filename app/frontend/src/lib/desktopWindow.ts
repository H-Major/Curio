// 仅用于窗口交互，权限由本机会话提供。
export function isDesktopWindow() {
  return document.documentElement.hasAttribute('data-curio-desktop');
}
