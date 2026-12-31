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
    acknowledgment: '',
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

// Changing devices cancels the current timeline before starting the other one.
export function usePreviewTour(
  stage: Ref<HTMLElement | undefined>,
  active: () => boolean,
  mode: () => 'desktop' | 'mobile' | 'paging',
) {
  const tr = useDisplayText();
  const english = useIntroEnglish();
  const scene = ref(initialScene());
  const { pointer, place, move, click } = useTourPointer(stage);

  function* type(key: 'draft' | 'acknowledgment' | 'result', text: string) {
    for (const char of text) {
      scene.value[key] += char;
      yield Math.min(65, 1400 / text.length);
    }
  }

  function* playMobile() {
    const frame = scene.value;
    yield 1050;
    frame.sent = true;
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
    frame.done = true;
    pointer.target = '';
  }

  function* playDesktop(paging: boolean) {
    const task = paging ? pagination.frontend : frontend;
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
    yield 650;
    yield* type('acknowledgment', tr('好的，我来确认一下。'));
    yield 1600;
    frame.sent = true;
    yield 1250;
    if (paging) {
      yield* click('source');
      pointer.target = '';
      frame.linux = true;
      frame.read = true;
      yield 2800;
      frame.replied = true;
      yield 3100;
      yield* click('client');
      pointer.target = '';
      frame.linux = false;
      yield 1650;
    } else {
      yield 1950;
      frame.replied = true;
      yield 2450;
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
    [active, english, mode],
    ([playing, , view], _, cleanup) => {
      const mobile = view === 'mobile';
      const paging = view === 'paging';
      pointer.target = '';
      pointer.pressing = false;
      scene.value = initialScene();
      if (!playing) {
        Object.assign(scene.value, {
          asked: true,
          acknowledgment: tr('好的，我来确认一下。'),
          sent: true,
          linux: mobile,
          filtered: mobile,
          replied: true,
          read: true,
          result: tr(paging ? pagination.frontend.result : frontend.result),
          done: true,
        });
        return;
      }
      const steps = mobile ? playMobile() : playDesktop(paging);
      cleanup(playSteps(steps));
    },
    { immediate: true },
  );

  return { scene, pointer, place };
}
