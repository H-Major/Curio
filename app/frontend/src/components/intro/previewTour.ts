import { ref, watch, type Ref } from 'vue';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';
import { frontend } from './conversation';

function initialScene() {
  return {
    dragging: false,
    hovering: false,
    reference: false,
    draft: '',
    sent: false,
    drawer: false,
    menu: false,
    filtered: false,
    linux: false,
    replied: false,
    read: false,
    result: '',
    files: false,
    testFile: false,
    done: false,
  };
}

export type Scene = ReturnType<typeof initialScene>;

export function activity(scene: Scene, host: string) {
  return host === 'Linux'
    ? { generating: scene.sent && !scene.replied, unread_completed: scene.replied && !scene.read }
    : { generating: scene.sent && !scene.done };
}

// Both screens read one timeline, including when the viewport changes mid-scene.
export function usePreviewTour(stage: Ref<HTMLElement | undefined>, active: () => boolean) {
  const tr = useDisplayText();
  const english = useIntroEnglish();
  const scene = ref(initialScene());
  const target = ref('');
  const pressing = ref(false);
  const position = ref({ left: '65%', top: '70%' });
  const touching = ref(false);

  function place() {
    const root = stage.value;
    if (!root || !target.value) return;
    const device = touching.value ? '.handset' : '.computer';
    const element = root.querySelector(device + ' [data-tour="' + target.value + '"]');
    if (!element) return;
    const bounds = root.getBoundingClientRect();
    const rect = element.getBoundingClientRect();
    position.value = {
      left: rect.left - bounds.left + rect.width * (target.value === 'drop' ? 0.22 : 0.5) + 'px',
      top: rect.top - bounds.top + rect.height / 2 + 'px',
    };
  }

  function move(name: string, phone = false) {
    touching.value = phone;
    target.value = name;
    place();
  }

  function* click(name: string, phone = false) {
    move(name, phone);
    yield touching.value ? 180 : 480;
    pressing.value = true;
    yield 180;
    pressing.value = false;
  }

  function* type(key: 'draft' | 'result', text: string) {
    for (const char of text) {
      scene.value[key] += char;
      yield Math.min(65, 1400 / text.length);
    }
  }

  function* openBackend() {
    const frame = scene.value;
    yield* click('drawer', true);
    frame.drawer = true;
    yield 950;
    yield* click('picker', true);
    frame.menu = true;
    yield 900;
    yield* click('linux', true);
    frame.filtered = true;
    frame.menu = false;
    yield 550;
    frame.replied = true;
    yield 1150;
    yield* click('source', true);
    frame.read = true;
    frame.linux = true;
    yield 320;
    frame.drawer = false;
    target.value = '';
  }

  function* play() {
    const frame = scene.value;
    yield 1250;
    move('source');
    yield 650;
    pressing.value = true;
    yield 180;
    frame.dragging = true;
    pressing.value = false;
    yield 360;
    move('drop');
    yield 930;
    frame.hovering = true;
    yield 620;
    frame.dragging = false;
    frame.hovering = false;
    frame.reference = true;
    yield 950;
    yield* type('draft', tr(frontend.followUp));
    yield 380;
    yield* click('send');
    frame.reference = false;
    frame.draft = '';
    frame.sent = true;
    target.value = '';
    yield 1250;
    yield* openBackend();
    yield 2100;
    yield* type('result', tr(frontend.result));
    frame.done = true;
    yield 950;
    yield* click('tools');
    frame.files = true;
    yield 430;
    yield* click('test');
    frame.testFile = true;
    yield 470;
    yield* click('close');
    frame.files = false;
    target.value = '';
  }

  watch(
    [active, english],
    ([playing], _, cleanup) => {
      target.value = '';
      pressing.value = false;
      scene.value = initialScene();
      if (!playing) {
        Object.assign(scene.value, {
          sent: true,
          linux: true,
          filtered: true,
          replied: true,
          read: true,
          result: tr(frontend.result),
          done: true,
        });
        return;
      }
      const steps = play();
      let timer: ReturnType<typeof setTimeout>;
      function advance() {
        clearTimeout(timer);
        if (document.hidden) return;
        const step = steps.next();
        if (!step.done) timer = setTimeout(advance, step.value);
      }
      document.addEventListener('visibilitychange', advance);
      advance();
      cleanup(() => {
        document.removeEventListener('visibilitychange', advance);
        clearTimeout(timer);
      });
    },
    { immediate: true },
  );

  return { scene, target, pressing, touching, position, place };
}
