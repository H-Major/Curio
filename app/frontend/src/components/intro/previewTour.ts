import { ref, watch, type Ref } from 'vue';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer } from './tour';
import { exchange, frontend, pagination, requests, routeCheck } from './conversation';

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
    check: '',
    requestCount: 0,
    pending: false,
    replyDraft: '',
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

  function* type(
    key: 'draft' | 'acknowledgment' | 'check' | 'replyDraft' | 'result',
    text: string,
    duration = 1400,
  ) {
    for (const char of text) {
      scene.value[key] += char;
      yield Math.min(85, duration / text.length);
    }
  }

  function* switchChat(toBackend: boolean, mobile: boolean) {
    const frame = scene.value;
    if (mobile) {
      yield* click('drawer', true);
      frame.drawer = true;
      yield 900;
      yield* click('picker', true);
      frame.menu = true;
      yield 950;
      yield* click(toBackend ? 'linux' : 'all', true);
      frame.filtered = toBackend;
      frame.menu = false;
      yield 900;
    }
    yield* click(toBackend ? 'source' : 'client', mobile);
    pointer.target = '';
    frame.linux = toBackend;
    if (toBackend) frame.read = true;
    if (mobile) {
      yield 320;
      frame.drawer = false;
    }
  }

  function* checkAndReply() {
    const frame = scene.value;
    yield 2200;
    yield* type('check', tr(routeCheck), 2400);
    yield 950;
    while (frame.requestCount < requests.length) {
      frame.requestCount++;
      frame.pending = true;
      yield 1250;
      frame.pending = false;
      yield 1150;
    }
    yield* type('replyDraft', tr(exchange[1]), 2600);
    frame.replied = true;
    yield 3200;
  }

  function* compose(followUp: string) {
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
    yield* type('draft', tr(followUp));
    yield 380;
    yield* click('send');
    frame.reference = false;
    frame.draft = '';
    pointer.target = '';
  }

  function* play(view: 'desktop' | 'mobile' | 'paging') {
    const frame = scene.value;
    const mobile = view === 'mobile';
    const paging = view === 'paging';
    const task = paging ? pagination.frontend : frontend;
    if (!mobile) yield* compose(task.followUp);
    frame.asked = true;
    yield mobile ? 1800 : 650;
    yield* type('acknowledgment', tr('好的，我来确认一下。'));
    yield 1600;
    frame.sent = true;
    yield paging ? 1250 : 2400;
    yield* switchChat(true, mobile);
    if (paging) {
      yield 2800;
      frame.replied = true;
      yield 3100;
    } else {
      yield* checkAndReply();
    }
    yield* switchChat(false, mobile);
    yield paging ? 1650 : 2400;
    yield* type('result', tr(task.result), paging ? 1400 : 2400);
    frame.done = true;
    if (paging || mobile) return;
    yield 1600;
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
      const paging = view === 'paging';
      pointer.target = '';
      pointer.pressing = false;
      scene.value = initialScene();
      if (!playing) {
        Object.assign(scene.value, {
          asked: true,
          acknowledgment: tr('好的，我来确认一下。'),
          sent: true,
          replied: true,
          read: true,
          result: tr(paging ? pagination.frontend.result : frontend.result),
          done: true,
        });
        return;
      }
      cleanup(playSteps(play(view)));
    },
    { immediate: true },
  );

  return { scene, pointer, place };
}
