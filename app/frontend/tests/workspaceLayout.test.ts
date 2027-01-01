import { afterEach, expect, it, vi } from 'vitest';
import { installLayoutStyles, mobileLayout } from '@/lib/workspaceLayout';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute('data-curio-desktop');
});

it('同宽时区分触屏电脑、桌面模式 iPad 和桌面壳', () => {
  vi.stubGlobal('navigator', { userAgent: '', platform: 'Win32', maxTouchPoints: 5 });
  expect(mobileLayout(320)).toBe(false);
  vi.stubGlobal('navigator', { userAgent: '', platform: 'MacIntel', maxTouchPoints: 5 });
  expect(mobileLayout(959)).toBe(true);
  document.documentElement.setAttribute('data-curio-desktop', '');
  expect(mobileLayout(390)).toBe(false);
});

it('手机和平板的工作区及浮层随分屏切换样式', () => {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('iPhone');
  vi.stubGlobal('innerWidth', 390);
  const layers = [document.createElement('div'), document.createElement('div')];
  const stop = installLayoutStyles(...layers);
  try {
    expect(layers.every((el) => el.hasAttribute('data-mobile-layout'))).toBe(true);
    vi.stubGlobal('innerWidth', 960);
    window.dispatchEvent(new Event('resize'));
    expect(layers.some((el) => el.hasAttribute('data-mobile-layout'))).toBe(false);
  } finally {
    stop();
  }
});
