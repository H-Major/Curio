const replayDelay = 1500;

export function startCardMotion(page: HTMLElement) {
  const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const cards = page.querySelectorAll('[data-scene]');
  const timers = new Map<Element, number>();

  // Each later step moves the replay back, including steps rendered asynchronously.
  function onEnd(event: AnimationEvent) {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const card = target.closest('[data-scene][data-playing]');
    if (!card || (card.matches('.markdown-stage') && !target.matches('.demo-tasks input'))) return;

    window.clearTimeout(timers.get(card));
    const timer = window.setTimeout(() => {
      timers.delete(card);
      if (!card.isConnected || !card.hasAttribute('data-playing')) return;
      // Short steps (e.g. waveform bars) can finish well before the rest of the card.
      const steps = card.getAnimations?.({ subtree: true });
      if (steps?.some((step) => 'animationName' in step && step.playState === 'running')) return;
      card.removeAttribute('data-playing');
      // Commit the static style before reapplying the same CSS animation names.
      void getComputedStyle(target).animationName;
      card.setAttribute('data-playing', '');
    }, replayDelay);
    timers.set(card, timer);
  }

  function stop() {
    for (const timer of timers.values()) window.clearTimeout(timer);
    timers.clear();
    for (const card of cards) card.removeAttribute('data-playing');
  }

  function sync() {
    if (document.hidden || preference?.matches) return stop();
    for (const card of cards) card.setAttribute('data-playing', '');
  }

  page.addEventListener('animationend', onEnd);
  document.addEventListener('visibilitychange', sync);
  preference?.addEventListener?.('change', sync);
  sync();
  return () => {
    page.removeEventListener('animationend', onEnd);
    document.removeEventListener('visibilitychange', sync);
    preference?.removeEventListener?.('change', sync);
    stop();
  };
}
