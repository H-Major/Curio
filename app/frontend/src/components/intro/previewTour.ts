import { ref, watch, type Ref } from 'vue';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer } from './tour';
import { frontend, pagination } from './conversation';

export function initialScene() {
  return {
    dragging: false,
    hovering: false,
    reference: false,
    draft: '',
    asked: false,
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
export function usePreviewTour(
  stage: Ref<HTMLElement | undefined>,
  active: () => boolean,
  paging = false,
) {
  const task = paging ? pagination.frontend : frontend;
  const tr = useDisplayText();
  const english = useIntroEnglish();
  const scene = ref(initialScene());
  const { pointer, place, move, click } = useTourPointer(stage);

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
    pointer.target = '';
  }

  function* play() {
    const frame = scene.value;
    yield 1250;
    move('source');
    yield 650;
    pointer.pressing = true;
    yield 180;
    frame.dragging = true;
    pointer.pressing = false;
    yield 360;
    move('drop');
    yield 930;
    frame.hovering = true;
    yield 620;
    frame.dragging = false;
    frame.hovering = false;
    frame.reference = true;
    pointer.target = '';
    yield 950;
    yield* type('draft', tr(task.followUp));
    yield 380;
    yield* click('send');
    frame.reference = false;
    frame.draft = '';
    frame.asked = true;
    pointer.target = '';
    if (paging) yield 850;
    frame.sent = true;
    yield 1250;
    if (paging) {
      yield* click('source');
      pointer.target = '';
      frame.linux = true;
      frame.read = true;
      yield 1850;
      frame.replied = true;
      yield 2450;
      yield* click('client');
      pointer.target = '';
      frame.linux = false;
      yield 900;
    } else {
      yield* openBackend();
      yield 2100;
    }
    yield* type('result', tr(task.result));
    frame.done = true;
    if (paging) return;
    yield 950;
    yield* click('tools');
    frame.files = true;
    yield 430;
    yield* click('test');
    frame.testFile = true;
    yield 470;
    yield* click('close');
    frame.files = false;
    pointer.target = '';
  }

  watch(
    [active, english],
    ([playing], _, cleanup) => {
      pointer.target = '';
      pointer.pressing = false;
      scene.value = initialScene();
      if (!playing) {
        Object.assign(scene.value, {
          asked: true,
          sent: true,
          linux: !paging,
          filtered: true,
          replied: true,
          read: true,
          result: tr(task.result),
          done: true,
        });
        return;
      }
      const steps = play();
      cleanup(playSteps(steps));
    },
    { immediate: true },
  );

  return { scene, pointer, place };
}
