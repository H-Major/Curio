import { ref, watch, type Ref } from 'vue';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer } from './tour';
import { frontend, pagination, requests, routeCheck } from './conversation';

const stepMs = 1500;
const desktopPreviewSpeed = 1.5;
export const drawerSlideMs = 480;
const drawerStepMs = 520;
const routeCheckMs = 2500;
export const fileSlideMs = 580;
const filePointerMs = 790;

export function initialScene() {
  return {
    dragging: false,
    hovering: false,
    reference: false,
    draft: '',
    asked: false,
    acknowledgment: '',
    sent: false,
    selectingChat: false,
    reviewSent: false,
    reviewReceived: false,
    drawer: false,
    closingDrawer: false,
    menu: false,
    filtered: false,
    linux: false,
    check: '',
    requestCount: 0,
    pending: false,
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

  function* type(key: 'draft' | 'acknowledgment' | 'result', text: string, speed = 1) {
    const interval = Math.min(85, 1400 / text.length) / speed;
    const chars = [...text];
    const waitAfterTyping = mode() !== 'desktop';
    for (const [index, char] of chars.entries()) {
      scene.value[key] += char;
      if (waitAfterTyping || index < chars.length - 1) yield interval;
    }
  }

  function* tap(target: string) {
    move(target, true);
    pointer.pressing = true;
    yield 240;
    pointer.pressing = false;
  }

  function* switchChat(toBackend: boolean, mobile: boolean) {
    const frame = scene.value;
    const target = toBackend ? 'source' : 'client';
    // Only the narrow Agent showcase pans away from the session list.
    const slideMs = mode() === 'paging' && stage.value
      ? Number(getComputedStyle(stage.value).getPropertyValue('--rail-slide-ms'))
      : 0;
    if (slideMs) {
      frame.selectingChat = true;
      yield slideMs + 100;
    }
    if (mobile) {
      // Let the drawer and menu settle before measuring the next tap target.
      yield* tap('drawer');
      frame.drawer = true;
      yield drawerStepMs;
      yield* tap('picker');
      frame.menu = true;
      yield drawerStepMs;
      yield* tap(toBackend ? 'linux' : 'all');
      frame.filtered = toBackend;
      frame.menu = false;
      yield drawerStepMs;
      yield* tap(target);
    } else {
      yield* click(target);
    }
    pointer.target = '';
    frame.linux = toBackend;
    if (toBackend) frame.read = true;
    if (slideMs) {
      yield 300;
      frame.selectingChat = false;
      yield slideMs;
    }
    if (mobile) {
      // Reveal the destination behind the drawer before starting its message timeline.
      frame.closingDrawer = true;
      yield drawerSlideMs;
      frame.drawer = false;
      frame.closingDrawer = false;
    }
  }

  function* checkRoute() {
    const frame = scene.value;
    const interval = routeCheckMs / (1 + 2 * requests.length);
    frame.check = tr(routeCheck);
    yield interval;
    while (frame.requestCount < requests.length) {
      frame.requestCount++;
      frame.pending = true;
      yield interval;
      frame.pending = false;
      yield interval;
    }
  }

  function* compose(followUp: string, paging: boolean) {
    const frame = scene.value;
    const dragSpeed = paging ? 2 : desktopPreviewSpeed;
    const dropTravelMs = 1300 / dragSpeed;
    const hoverAfterMs = 930 / dragSpeed;
    yield paging ? 1250 : 400;
    move('source');
    if (paging) yield 650;
    pointer.pressing = true;
    yield 180;
    frame.dragging = true;
    pointer.pressing = false;
    if (paging) yield 360 / dragSpeed;
    move('drop', false, dropTravelMs);
    yield hoverAfterMs;
    frame.hovering = true;
    yield paging ? 620 / dragSpeed : dropTravelMs - hoverAfterMs;
    frame.dragging = false;
    frame.hovering = false;
    frame.reference = true;
    if (paging) {
      pointer.target = '';
      yield 950;
    }
    yield* type('draft', tr(followUp), paging ? 1 : desktopPreviewSpeed);
    if (paging) yield 380;
    yield* click('send');
    frame.reference = false;
    frame.draft = '';
    if (paging) pointer.target = '';
  }

  function* play(view: 'desktop' | 'mobile' | 'paging') {
    const frame = scene.value;
    const mobile = view === 'mobile';
    const paging = view === 'paging';
    const task = paging ? pagination.frontend : frontend;
    if (!mobile) yield* compose(task.followUp, paging);
    frame.asked = true;
    if (view !== 'desktop') yield paging ? 650 : stepMs;
    const acknowledgment = tr('好的，我来确认一下。');
    if (paging) yield* type('acknowledgment', acknowledgment);
    else frame.acknowledgment = acknowledgment;
    if (view !== 'desktop') yield paging ? 1600 : stepMs;
    frame.sent = true;
    if (view !== 'desktop') yield paging ? 1250 : stepMs;
    yield* switchChat(true, mobile);
    if (paging) {
      yield 1700;
      frame.reviewSent = true;
      yield 2100;
      frame.reviewReceived = true;
      yield 2200;
    } else yield* checkRoute();
    frame.replied = true;
    yield paging ? 3100 : stepMs;
    yield* switchChat(false, mobile);
    yield paging ? 1650 : stepMs;
    if (paging) yield* type('result', tr(task.result));
    else frame.result = tr(task.result);
    frame.done = true;
    if (paging || mobile) return;
    yield stepMs;
    yield* click('tools');
    frame.files = true;
    yield fileSlideMs + 150;
    yield* click('test', false, filePointerMs);
    frame.testFile = true;
    yield 470;
    yield* click('close', false, filePointerMs);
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
    { immediate: true, flush: 'post' },
  );

  return { scene, pointer, place };
}
