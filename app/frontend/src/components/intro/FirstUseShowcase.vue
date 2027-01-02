<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import DemoWorkspace from './DemoWorkspace.vue';
import DemoPointer from './DemoPointer.vue';
import { useIntroEnglish } from './language';
import { initialScene } from './previewTour';
import { playSteps, useCameraWidth, useTourPointer } from './tour';
import { locateControl } from '@/demo/targets';
import { compactConversationWidth, type FirstUseFrame } from '@/demo/firstUse';

const props = defineProps<{ playing: boolean; desktopLayout: boolean }>();
const ready = ref(false);
const stage = ref<HTMLElement>();
const desktop = ref<HTMLElement>();
const scene = initialScene();
const frame = ref<FirstUseFrame>({ page: props.playing ? 'scan' : 'connections', download: 0 });
const { pointer, move, click } = useTourPointer(desktop);
const width = useCameraWidth(stage);
const compact = computed(() => width.value < 600);
const wideFraming = computed(() => props.desktopLayout && !compact.value);
const demoFrame = computed(() => ({ ...frame.value, wide: wideFraming.value }));

// All shots use the same desktop coordinates, including on touch screens. Scale the
// desktop and its cursor together, never the iframe viewport or the outer frame.
const screen = { width: 1024, height: 680 };
const aspect = screen.width / screen.height;
type Framing = { x: number; y: number; span: number };
type Shot = Framing & { ms: number; desktop?: Framing };
const wide = { x: screen.width / 2, y: screen.height / 2, span: screen.width, ms: 800 };
const shot = ref<Shot>(wide);
const camera = computed(() => {
  const { ms, desktop } = shot.value;
  const { x, y, span } = wideFraming.value && desktop ? desktop : shot.value;
  // Widen shared shots around their existing focus points.
  const visibleWidth = wideFraming.value && !desktop ? (span + screen.width) / 2 : span;
  const zoom = screen.width / visibleWidth;
  const left = Math.max(screen.width * (1 - zoom), Math.min(0, wide.x - x * zoom));
  const top = Math.max(screen.height * (1 - zoom), Math.min(0, wide.y - y * zoom));
  return {
    width: screen.width + 'px',
    height: screen.height + 'px',
    scale: width.value / screen.width,
    transform: `translate(${left}px, ${top}px) scale(${zoom})`,
    '--travel-time': ms + 'ms',
    '--cursor-scale': Math.min(1.25, Math.max(0.72, 600 / width.value)),
  };
});

function control(target: string) {
  if (!desktop.value) return null;
  return locateControl(desktop.value, target, false) as HTMLElement | null;
}

function focus(target: string, span: number, ms = 800) {
  const rect = control(target)?.getBoundingClientRect();
  if (rect) shot.value = { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, span, ms };
}

// Wait for the lazy dialog before starting its reading time, even on a slow connection.
function* waitFor(target: string) {
  for (let tries = 0; tries < 150; tries++) {
    if (control(target)?.matches(':enabled')) return true;
    yield 100;
  }
  pointer.target = '';
  return false;
}

function* play() {
  frame.value = { page: 'scan', download: 0 };
  yield 380;
  shot.value = { ...wide, y: 323, span: 684, ms: 980 };
  yield 1210;
  frame.value.page = 'connections';
  yield 1450;

  move('detected');
  const card = control('installer')?.getBoundingClientRect();
  if (card) {
    shot.value = {
      x: card.left + 162,
      y: card.top + 72,
      span: 360,
      ms: 940,
      desktop: { ...wide, y: 320, span: 868 },
    };
  }
  yield 240;
  yield* click('install', false, 670);
  // Park the cursor beside the progress label while the download runs.
  if (card) {
    pointer.travelMs = 420;
    pointer.position = { left: card.right - 26 + 'px', top: card.bottom - 23 + 'px' };
  }
  for (const percent of [7, 19, 38, 52, 59, 78, 94, 100]) {
    frame.value.download = percent;
    yield percent === 100 ? 490 : 130;
  }
  frame.value.download = 'installed';
  yield 1050;

  focus('summary', 694, 960);
  yield 370;
  yield* click('projects', false, 680);
  shot.value = wide;
  yield 180;
  frame.value.page = 'projects';
  yield 860;

  // Follow the first checked directory across to its session picker.
  if (!(yield* waitFor('sessions'))) return;
  const button = control('sessions')?.getBoundingClientRect();
  if (button) {
    const span = Math.max(638, button.right + 48);
    shot.value = { x: span / 2, y: button.top, span, ms: 820 };
  }
  yield 1030;
  yield* click('sessions');
  control('sessions')?.click();
  if (!(yield* waitFor('selectAll'))) return;

  const small = compact.value;
  const dialog = control('sessionDialog')?.getBoundingClientRect();
  const overview = { ...wide, span: 884 };
  shot.value =
    small && dialog ? { x: dialog.left + 242, y: dialog.top + 170, span: 554, ms: 640 } : overview;
  yield 1460;
  if (small) focus('selectAll', 460);
  yield* click('selectAll', false, small ? 850 : 520);
  control('selectAll')?.click();
  if (!(yield* waitFor('confirm'))) return;
  shot.value = overview;
  yield small ? 920 : 630;
  yield* click('confirm', false, 490);
  frame.value.closingDialog = true;
  yield 210;
  control('confirm')?.click();
  frame.value.closingDialog = false;

  // Frame the selected chat count and the import button together.
  if (small) focus('importBatch', 714);
  else shot.value = { ...wide, span: 962, y: 356 };
  yield 1050;
  yield* click('importBatch');
  frame.value.page = 'importing';
  yield 640;

  // Establish the workspace before tracking across it to the imported conversations.
  shot.value = wide;
  yield 320;
  frame.value.page = 'sidebar';
  yield 820;
  const album = control('album')?.getBoundingClientRect();
  const chat = control('importedChat');
  if (!album || !chat) return;
  move('importedChat', false, 880);
  yield 200;
  // Include the Projects heading while the pointer settles beside the first title.
  const span = (album.height + 36) * aspect;
  shot.value = { x: 0, y: album.bottom + 2 - span / aspect / 2, span, ms: 1040 };
  yield 1200;
  yield* click('importedChat', false, 0);
  chat.click();
  yield 100;
  pointer.target = '';
  // Leave the selection and the saved exchange in view until the visitor scrolls away.
  const pane = control('branch-pane-single')?.getBoundingClientRect();
  if (pane)
    shot.value = {
      x: 0,
      y: 0,
      span: pane.left + compactConversationWidth,
      ms: 1060,
      desktop: wide,
    };
}

watch(
  [() => props.playing, ready, useIntroEnglish()],
  ([playing, loaded], _, cleanup) => {
    pointer.target = '';
    pointer.pressing = false;
    shot.value = wide;
    if (playing && loaded) cleanup(playSteps(play()));
    else frame.value = { page: playing ? 'scan' : 'connections', download: 0 };
  },
  { immediate: true },
);
</script>

<template>
  <div
    ref="stage"
    class="stage"
    :class="{ playing: playing && ready, 'desktop-stage': desktopLayout }"
    :style="{ '--aspect': aspect }"
  >
    <div ref="desktop" class="computer" :style="camera">
      <DemoWorkspace :scene="scene" :first-use="demoFrame" local-only @ready="ready = true" />
      <Transition name="cursor">
        <DemoPointer :pointer="pointer" />
      </Transition>
    </div>
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  margin-inline: auto;
  width: min(100%, (100svh - 106px) * var(--aspect));
  aspect-ratio: var(--aspect);
  overflow: hidden;
  border-radius: clamp(10px, 2cqi, 18px);
  background: var(--bg-canvas);
  box-shadow:
    0 0 0 1px var(--brand-screen-border),
    var(--brand-screen-shadow);
}
.desktop-stage {
  max-width: 768px;
}
.computer {
  display: flex;
  position: absolute;
  transform-origin: top left;
}
.computer :deep(.pointer) {
  transform: scale(var(--cursor-scale));
  transform-origin: 4px 4px;
}
@media (prefers-reduced-motion: no-preference) {
  .cursor-enter-active {
    animation: appear 180ms ease;
  }
  .cursor-leave-active {
    animation: appear 220ms ease reverse;
  }
  @keyframes appear {
    from {
      opacity: 0;
    }
  }
  .playing .computer {
    transition: transform var(--travel-time) cubic-bezier(0.42, 0, 0.18, 1);
  }
}
</style>
