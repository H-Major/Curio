// Keep the original staggered CSS timings and wait for the last step of each card.
function loopCard(scene: Element) {
  const steps = scene
    .getAnimations({ subtree: true })
    .filter((step) => step instanceof CSSAnimation);
  const end = (step: Animation) => Number(step.effect?.getComputedTiming().endTime);
  const last = steps.reduce<Animation | undefined>(
    (latest, step) => (!latest || end(step) > end(latest) ? step : latest),
    undefined,
  );
  if (!last?.effect || !Number.isFinite(end(last))) return;

  last.effect.updateTiming({ endDelay: 3000 });
  last.onfinish = () => {
    if (!scene.isConnected || !scene.closest('[data-playing]')) return;
    for (const step of steps) {
      if (step.playState === 'finished') step.play();
    }
  };
}

export function startCardMotion(page: HTMLElement) {
  const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const cards = page.querySelectorAll('[data-scene]');
  // Markdown creates its task input asynchronously. Ignore the editor's own transitions.
  function onTaskStart(event: AnimationEvent) {
    if (!(event.target instanceof HTMLInputElement) || event.pseudoElement) return;
    const card = event.target.closest('.demo-tasks[data-playing]');
    if (!card || typeof CSSAnimation === 'undefined') return;
    if (event.target.getAnimations().some((step) => step.effect?.getTiming().endDelay)) return;
    loopCard(event.target);
  }
  function sync() {
    const active = !document.hidden && !preference?.matches;
    for (const card of cards) card.toggleAttribute('data-playing', active);
    if (active && typeof CSSAnimation !== 'undefined') {
      for (const card of cards) {
        if (!card.matches('.markdown-stage')) loopCard(card);
      }
    }
  }
  page.addEventListener('animationstart', onTaskStart);
  sync();
  document.addEventListener('visibilitychange', sync);
  preference?.addEventListener('change', sync);
  return () => {
    page.removeEventListener('animationstart', onTaskStart);
    document.removeEventListener('visibilitychange', sync);
    preference?.removeEventListener('change', sync);
  };
}
