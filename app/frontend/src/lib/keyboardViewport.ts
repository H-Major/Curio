// WebKit can exclude the status bar even when displaying an edge-to-edge page.
// The safe area can change independently of window/visualViewport resize.
function installIOSViewportHeight() {
  if (!window.CSS?.supports('-webkit-touch-callout', 'none')) return;

  const root = document.documentElement;
  const inset = document.createElement('div');
  inset.style.cssText =
    'position:fixed;top:0;left:0;width:0;height:env(safe-area-inset-top,0px);visibility:hidden';
  document.body.append(inset);
  let top = 0;

  function measure() {
    const { innerHeight, innerWidth, screen, visualViewport } = window;
    const visible =
      visualViewport && Math.abs(visualViewport.scale - 1) < 0.01 ? visualViewport.height : 0;
    const height = Math.max(innerHeight, visible);
    const missing = screen.height - height;
    const recover =
      innerWidth === screen.width && top > 0 && missing > 0 && Math.abs(missing - top) <= 1;
    root.style.setProperty('--ios-window-height', `${recover ? screen.height : height}px`);
  }

  new ResizeObserver(([entry]) => {
    top = entry.contentRect.height;
    measure();
  }).observe(inset);
  measure();
  window.addEventListener('resize', measure);
  window.addEventListener('pageshow', measure);
  window.visualViewport?.addEventListener('resize', measure);
}

// Some mobile browsers shrink only the visual viewport when the keyboard opens.
export function installKeyboardViewport() {
  installIOSViewportHeight();
  const app = document.getElementById('app');
  const viewport = window.visualViewport;
  if (!app || !viewport || !window.matchMedia('(any-pointer: coarse)').matches) return;

  let adjusted = false;
  let lastHeight = 0;
  let lastTop = 0;

  const update = () => {
    let focused = document.activeElement;
    // A remote workspace can be mounted inside a shadow root.
    while (focused?.shadowRoot?.activeElement) focused = focused.shadowRoot.activeElement;
    const editing =
      focused instanceof HTMLElement &&
      (focused.matches('textarea, input') || focused.isContentEditable) &&
      !!focused.closest('.workspace-shell');

    // 连续收放也要使用最初和最后几十像素。失焦时等可见区恢复，缩放交给浏览器。
    const unzoomed = Math.abs(viewport.scale - 1) < 0.01;
    const gap = window.innerHeight - viewport.height;
    const adjust =
      (editing || adjusted) &&
      unzoomed &&
      viewport.height > 0 &&
      (gap > 1 || (adjusted && viewport.offsetTop > 0));
    // 直接使用本次可见边界。顶部平移可能晚于高度到达，不能让 CSS 再追赶一次。
    if (adjust) {
      const height = Math.floor(viewport.height);
      const top = Math.max(0, viewport.pageTop);
      if (!adjusted || height !== lastHeight) {
        app.style.setProperty('--keyboard-viewport-height', `${height}px`);
        app.dataset.keyboardViewport = height < 340 ? 'short' : '';
      }
      if (!adjusted || top !== lastTop) app.style.setProperty('--keyboard-viewport-top', `${top}px`);
      lastHeight = height;
      lastTop = top;
    } else if (adjusted) {
      delete app.dataset.keyboardViewport;
      app.style.removeProperty('--keyboard-viewport-height');
      app.style.removeProperty('--keyboard-viewport-top');
    }
    adjusted = adjust;
  };

  viewport.addEventListener('resize', update);
  viewport.addEventListener('scroll', update);
  window.addEventListener('scroll', update);
  window.addEventListener('resize', update);
  document.addEventListener('focusin', update);
  document.addEventListener('focusout', update);
}
