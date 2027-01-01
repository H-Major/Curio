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

  let frame = 0;
  let adjusted = false;

  const update = () => {
    frame = 0;
    let focused = document.activeElement;
    // A remote workspace can be mounted inside a shadow root.
    while (focused?.shadowRoot?.activeElement) focused = focused.shadowRoot.activeElement;
    const editing =
      focused instanceof HTMLElement &&
      (focused.matches('textarea, input') || focused.isContentEditable) &&
      focused.closest('.workspace-shell');

    // Small differences can come from the browser toolbar. At zoom, leave panning
    // and sizing to the browser. Keep the correction through blur until the viewport recovers.
    if (
      (editing || adjusted) &&
      Math.abs(viewport.scale - 1) < 0.01 &&
      viewport.height > 0 &&
      window.innerHeight - viewport.height >= 80
    ) {
      app.style.setProperty('--keyboard-viewport-height', `${Math.floor(viewport.height)}px`);
      app.style.setProperty('--keyboard-viewport-top', `${Math.max(0, viewport.offsetTop)}px`);
      app.dataset.keyboardViewport = viewport.height < 340 ? 'short' : '';
      adjusted = true;
    } else if (adjusted) {
      delete app.dataset.keyboardViewport;
      app.style.removeProperty('--keyboard-viewport-height');
      app.style.removeProperty('--keyboard-viewport-top');
      adjusted = false;
    }
  };

  function schedule() {
    if (!frame) frame = window.requestAnimationFrame(update);
  }

  viewport.addEventListener('resize', schedule);
  viewport.addEventListener('scroll', schedule);
  window.addEventListener('resize', schedule);
  document.addEventListener('focusin', schedule);
  document.addEventListener('focusout', schedule);
}
