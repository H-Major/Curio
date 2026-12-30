// Some mobile browsers shrink only the visual viewport when the keyboard opens.
export function installKeyboardViewport() {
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
