import { onTestFinished, vi } from 'vitest';

// 模拟同一台平板在分屏与全屏间切换，单改窗口宽度仍是电脑。
export function mobileViewport(width: number) {
  const ua = vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Android Tablet');
  onTestFinished(() => ua.mockRestore());
  vi.stubGlobal('innerWidth', width);
}
