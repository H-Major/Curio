import { afterEach, expect, it, vi } from 'vitest';
import { installKeyboardViewport } from '@/lib/keyboardViewport';

const style = document.documentElement.style;
afterEach(() => {
  vi.unstubAllGlobals();
  style.removeProperty('--device-top-inset');
  style.removeProperty('--standalone-window-height');
});

it('recovers only a missing status bar on a full-width standalone window', () => {
  const viewport = Object.assign(new EventTarget(), { height: 812, scale: 1 });
  const browser = Object.assign(new EventTarget(), {
    matchMedia: () => ({ matches: true }),
    CSS: { supports: () => true },
    screen: { width: 402, height: 874 },
    innerWidth: 402,
    innerHeight: 812,
    visualViewport: viewport,
  });
  vi.stubGlobal('window', browser);
  style.setProperty('--device-top-inset', '62px');
  const height = () => style.getPropertyValue('--standalone-window-height');
  installKeyboardViewport();
  expect(height()).toBe('874px');

  browser.innerHeight = 874;
  browser.dispatchEvent(new Event('pageshow'));
  expect(height()).toBe('874px');

  browser.innerWidth = 360;
  browser.innerHeight = 812;
  browser.dispatchEvent(new Event('resize'));
  expect(height()).toBe('812px');

  browser.innerWidth = 402;
  browser.innerHeight = viewport.height = 755;
  viewport.dispatchEvent(new Event('resize'));
  expect(height()).toBe('755px');

  browser.innerWidth = browser.screen.width = 874;
  browser.innerHeight = browser.screen.height = viewport.height = 402;
  style.setProperty('--device-top-inset', '0px');
  browser.dispatchEvent(new Event('resize'));
  expect(height()).toBe('402px');
});
