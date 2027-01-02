import { mobileLayout } from './workspaceLayout';

// Capture also covers teleported menus and controls that stop propagation.
export function installButtonPress() {
  let active: HTMLElement | null = null;
  let pointerId: number;

  function release(event?: PointerEvent) {
    if (!active || (event && event.pointerId !== pointerId)) return;
    active.removeEventListener('pointerleave', release);
    delete active.dataset.iconPressed;
    active = null;
  }

  function press(event: PointerEvent) {
    if (!mobileLayout(window.innerWidth) || !event.isPrimary || event.button !== 0) return;
    release();
    if (!(event.target instanceof Element)) return;
    const button = event.target.closest<HTMLElement>('button, [role="button"], [role="menuitem"]');
    if (!button || button.matches(':disabled, [aria-disabled="true"], [data-disabled]')) return;
    if (!button.querySelector('svg, [data-brand-icon]')) return;

    active = button;
    pointerId = event.pointerId;
    button.dataset.iconPressed = '';
    button.addEventListener('pointerleave', release);
  }

  const reset = () => release();
  document.addEventListener('pointerdown', press, true);
  document.addEventListener('pointerup', release, true);
  document.addEventListener('pointercancel', release, true);
  window.addEventListener('blur', reset);
  window.addEventListener('resize', reset);
}
