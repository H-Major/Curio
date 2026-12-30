export function observeSceneMotion(
  scenes: NodeListOf<Element>,
  setPlaying: (scene: Element, playing: boolean) => void,
) {
  if (typeof IntersectionObserver === 'undefined') return;

  const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const fullyVisible = new Set<Element>();
  const played = new Set<Element>();
  let observer: IntersectionObserver | undefined;
  let topInset: number | undefined;

  function startVisibleScenes() {
    if (document.hidden || preference?.matches) return;
    for (const scene of fullyVisible) {
      if (played.has(scene)) continue;
      played.add(scene);
      setPlaying(scene, true);
    }
  }

  function syncPreference() {
    if (preference?.matches) {
      for (const scene of played) setPlaying(scene, false);
    } else {
      startVisibleScenes();
    }
  }

  function reset(scene: Element) {
    fullyVisible.delete(scene);
    if (played.delete(scene)) setPlaying(scene, false);
  }

  function setTopInset(height: number) {
    if (height === topInset) return;
    topInset = height;
    observer?.disconnect();
    fullyVisible.clear();
    observer = new IntersectionObserver(
      (entries, source) => {
        if (observer !== source) return;
        for (const entry of entries) {
          const scene = entry.target;
          if (entry.isIntersecting && entry.intersectionRatio === 1) fullyVisible.add(scene);
          else fullyVisible.delete(scene);
          // Only a full exit re-arms the scene, so small scrolls at the edge never replay it.
          if (!entry.isIntersecting) reset(scene);
        }
        startVisibleScenes();
      },
      { rootMargin: `-${height}px 0px 0px`, threshold: [0, 1] },
    );
    for (const scene of scenes) observer.observe(scene);
  }

  document.addEventListener('visibilitychange', startVisibleScenes);
  preference?.addEventListener?.('change', syncPreference);
  return {
    setTopInset,
    reobserve(scene: Element) {
      reset(scene);
      observer?.unobserve(scene);
      observer?.observe(scene);
    },
    disconnect() {
      observer?.disconnect();
      observer = undefined;
      document.removeEventListener('visibilitychange', startVisibleScenes);
      preference?.removeEventListener?.('change', syncPreference);
      for (const scene of played) setPlaying(scene, false);
    },
  };
}
