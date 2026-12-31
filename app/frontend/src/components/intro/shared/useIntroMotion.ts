import { nextTick, onBeforeUnmount, reactive, ref, watch, type Component } from 'vue';
import { observeSceneMotion } from '../cardMotion';

export function useIntroMotion(layout: () => Component) {
  const header = ref<HTMLElement>();
  const topMarker = ref<HTMLElement>();
  const compact = ref(typeof IntersectionObserver === 'undefined');
  const playingScenes = reactive(new Set<string>());

  // The preview moves between the hero and the download section. Remember the
  // section being read before a resize changes its position or dimensions.
  function readingPosition() {
    if (!window.scrollY) return;
    const section = document
      .elementFromPoint(window.innerWidth / 2, window.innerHeight / 3)
      ?.closest('main > section[id]');
    if (section) return { id: section.id, top: section.getBoundingClientRect().top };
  }
  let position: ReturnType<typeof readingPosition>;
  function rememberPosition() {
    position = readingPosition();
  }
  window.addEventListener('scrollend', rememberPosition);
  onBeforeUnmount(() => window.removeEventListener('scrollend', rememberPosition));
  watch(layout, async () => {
    const anchor = position ?? readingPosition();
    if (!anchor) return;
    await nextTick();
    const section = document.getElementById(anchor.id);
    if (!section) return;
    const box = section.getBoundingClientRect();
    const top = Math.max(anchor.top, window.innerHeight / 3 - box.height);
    window.scrollBy({ top: box.top - top, behavior: 'instant' });
    rememberPosition();
  });

  watch(
    [header, layout],
    (_, __, cleanup) => {
      let visibility: IntersectionObserver | undefined;
      let headerSize: ResizeObserver | undefined;
      const masthead = header.value;
      const page = masthead?.parentElement;
      if (!masthead || !page) return;
      const sceneMotion = observeSceneMotion(
        page.querySelectorAll('[data-scene]'),
        (scene, playing) => {
          const id = scene.getAttribute('data-scene');
          if (!id) return;
          if (playing) playingScenes.add(id);
          else playingScenes.delete(id);
          scene.toggleAttribute('data-playing', playing);
        },
      );
      cleanup(() => {
        sceneMotion?.disconnect();
        headerSize?.disconnect();
        visibility?.disconnect();
      });
      sceneMotion?.setTopInset(Math.floor(masthead.getBoundingClientRect().height));
      if (topMarker.value && typeof IntersectionObserver !== 'undefined') {
        visibility = new IntersectionObserver((entries) => {
          for (const entry of entries) {
            if (entry.target === topMarker.value) compact.value = !entry.isIntersecting;
            else entry.target.toggleAttribute('data-playing', entry.isIntersecting);
          }
        });
        visibility.observe(topMarker.value);
        for (const scene of page.querySelectorAll('[data-sky]')) visibility.observe(scene);
      }
      if (typeof ResizeObserver === 'undefined') return;
      headerSize = new ResizeObserver(([entry]) => {
        const height =
          entry.borderBoxSize?.[0]?.blockSize ?? masthead.getBoundingClientRect().height;
        page.style.setProperty('--intro-offset', height + 12 + 'px');
        sceneMotion?.setTopInset(Math.floor(height));
      });
      headerSize.observe(masthead);
    },
    { flush: 'post' },
  );

  return { header, topMarker, compact, playingScenes };
}
