import { ref, watch, type Ref } from 'vue';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer } from './tour';
import {
  agentChats,
  agentMessages,
  frontend,
  requests,
  routeCheck,
  type AgentId,
} from './conversation';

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
    agent: 'client' as AgentId,
    messageCount: 0,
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
  mode: () => 'desktop' | 'mobile' | 'agents',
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

  function* switchChat(target: AgentId, mobile: boolean) {
    const frame = scene.value;
    const toBackend = target === 'source';
    // Only the narrow Agent showcase pans away from the session list.
    const slideMs =
      mode() === 'agents' && stage.value
        ? Number(getComputedStyle(stage.value).getPropertyValue('--rail-slide-ms'))
        : 0;
    if (slideMs) {
      frame.selectingChat = true;
      yield slideMs + 40;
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
      yield* click(target, false, slideMs ? 310 : undefined);
    }
    pointer.target = '';
    if (mode() === 'agents') frame.agent = target;
    else {
      frame.linux = toBackend;
      if (toBackend) frame.read = true;
    }
    if (slideMs) {
      yield 160;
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

  function* compose(followUp: string, agents: boolean) {
    const frame = scene.value;
    const dragSpeed = agents ? 2 : desktopPreviewSpeed;
    const dropTravelMs = 1300 / dragSpeed;
    const hoverAfterMs = 930 / dragSpeed;
    yield agents ? 1250 : 400;
    move('source');
    if (agents) yield 650;
    pointer.pressing = true;
    yield 180;
    frame.dragging = true;
    pointer.pressing = false;
    if (agents) yield 360 / dragSpeed;
    move('drop', false, dropTravelMs);
    yield hoverAfterMs;
    frame.hovering = true;
    yield agents ? 620 / dragSpeed : dropTravelMs - hoverAfterMs;
    frame.dragging = false;
    frame.hovering = false;
    frame.reference = true;
    if (agents) {
      pointer.target = '';
      yield 950;
    }
    yield* type('draft', tr(followUp), agents ? 1 : desktopPreviewSpeed);
    if (agents) yield 380;
    yield* click('send');
    frame.reference = false;
    frame.draft = '';
    if (agents) pointer.target = '';
  }

  function* collaborate() {
    const frame = scene.value;
    yield* compose(agentChats.client.followUp, true);
    frame.asked = true;
    for (const message of agentMessages) {
      if (message.lead) {
        yield 450;
        yield* type('acknowledgment', tr(message.lead), 1.5);
        yield 630;
      } else yield 1000;
      frame.messageCount++;
      frame.acknowledgment = '';
      yield 1450;
      yield* switchChat(message.to, false);
    }
    yield 1150;
    yield* type('result', tr(agentChats.client.result));
    frame.done = true;
  }

  function* play(view: 'desktop' | 'mobile' | 'agents') {
    if (view === 'agents') return yield* collaborate();
    const frame = scene.value;
    const mobile = view === 'mobile';
    if (!mobile) yield* compose(frontend.followUp, false);
    frame.asked = true;
    if (mobile) yield stepMs;
    frame.acknowledgment = tr('好的，我来确认一下。');
    if (mobile) yield stepMs;
    frame.sent = true;
    if (mobile) yield stepMs;
    yield* switchChat('source', mobile);
    yield* checkRoute();
    frame.replied = true;
    yield stepMs;
    yield* switchChat('client', mobile);
    yield stepMs;
    frame.result = tr(frontend.result);
    frame.done = true;
    if (mobile) return;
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
      const agents = view === 'agents';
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
          messageCount: agents ? agentMessages.length : 0,
          result: tr(agents ? agentChats.client.result : frontend.result),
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
