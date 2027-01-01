import { afterEach, expect, it, vi } from 'vitest';
import { installKeyboardViewport } from '@/lib/keyboardViewport';

const style = document.documentElement.style;
afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
  style.removeProperty('--ios-window-height');
});

it('tracks a late status bar inset in a full-width iOS browser tab', () => {
  const viewport = Object.assign(new EventTarget(), { height: 812, scale: 1 });
  const browser = Object.assign(new EventTarget(), {
    matchMedia: (query: string) => ({ matches: query === '(display-mode: browser)' }),
    CSS: { supports: () => true },
    screen: { width: 402, height: 874 },
    innerWidth: 402,
    innerHeight: 812,
    visualViewport: viewport,
  });
  vi.stubGlobal('window', browser);
  let notifyInset!: (height: number) => void;
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(notify: (entries: { contentRect: { height: number } }[]) => void) {
        notifyInset = (height) => notify([{ contentRect: { height } }]);
      }
      observe() {}
    },
  );
  const height = () => style.getPropertyValue('--ios-window-height');
  installKeyboardViewport();
  expect(height()).toBe('812px');

  // The safe area can settle after pageshow without a window resize.
  notifyInset(62);
  expect(height()).toBe('874px');

  notifyInset(0);
  expect(height()).toBe('812px');
  notifyInset(62);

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
  notifyInset(0);
  browser.dispatchEvent(new Event('resize'));
  expect(height()).toBe('402px');
});
