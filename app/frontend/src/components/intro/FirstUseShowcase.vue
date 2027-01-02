<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import DemoWorkspace from './DemoWorkspace.vue';
import DemoPointer from './DemoPointer.vue';
import { useIntroEnglish } from './language';
import { initialScene } from './previewTour';
import { playSteps, useTourPointer } from './tour';
import { locateControl } from '@/demo/targets';
import type { FirstUseFrame } from '@/demo/firstUse';

const props = defineProps<{ playing: boolean }>();
const ready = ref(false);
const stage = ref<HTMLElement>();
const scene = initialScene();
const frame = ref<FirstUseFrame>({ page: props.playing ? 'scan' : 'connections', download: 0 });
const lens = ref<'full' | 'install' | 'batch'>('full');
const { pointer, move, click, place } = useTourPointer(stage);
const size = ref({ width: 760, height: 512 });
const sidebar = computed(() => frame.value.page === 'sidebar');
const camera = computed(() => {
  const { width, height } = size.value;
  const narrow = width < 610;
  const w = narrow ? 420 : 760;
  const h = narrow ? 638 : 512;
  // Keep a native viewport inside the iframe. Crop the final shot at the sidebar edge.
  const cropWidth = sidebar.value ? 260 : w;
  const cropHeight = sidebar.value ? 368 : h;
  const scale = Math.min(width / cropWidth, height / cropHeight);
  return {
    width: cropWidth * scale + 'px',
    height: cropHeight * scale + 'px',
    '--scale': scale,
    '--width': w + 'px',
    '--height': h + 'px',
  };
});
let observer: ResizeObserver | undefined;
onMounted(() => {
  if (!stage.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) => {
    size.value = entry.contentRect;
  });
  observer.observe(stage.value);
});
onBeforeUnmount(() => observer?.disconnect());

function control(target: string) {
  if (!stage.value) return null;
  return locateControl(stage.value, target, false) as HTMLButtonElement | null;
}

// Only these three clicks change local selection state. Wait for the lazy dialog before
// starting its reading time, even on a slow connection.
function* select(target: 'sessions' | 'selectAll' | 'confirm', pause: number) {
  // A broken or unavailable chunk must not leave a polling timer running forever.
  for (let tries = 0; !control(target)?.matches(':enabled'); tries++) {
    if (tries === 150) {
      pointer.target = '';
      return false;
    }
    yield 100;
  }
  yield pause;
  yield* click(target);
  control(target)?.click();
  return true;
}

function* play() {
  frame.value = { page: 'scan', download: 0 };
  yield 1450;
  frame.value.page = 'connections';
  yield 1700;
  lens.value = 'install';
  frame.value.focus = true;
  yield 640;
  move('detected');
  yield 120;
  yield* click('install', false, 520);
  pointer.target = '';
  for (const percent of [7, 19, 38, 52, 59, 78, 94, 100]) {
    frame.value.download = percent;
    yield percent === 100 ? 490 : 130;
  }
  frame.value.download = 'installed';
  yield 860;
  frame.value.focus = false;
  lens.value = 'full';
  yield 740;
  move('connection');
  yield 80;
  yield* click('projects');
  frame.value.page = 'projects';
  if (!(yield* select('sessions', 1550))) return;
  if (!(yield* select('selectAll', 1580))) return;
  if (!(yield* select('confirm', 660))) return;
  pointer.target = '';
  lens.value = 'batch';
  yield 1030;
  move('sessions');
  yield 120;
  yield* click('importBatch');
  pointer.target = '';
  frame.value.page = 'importing';
  yield 760;
  lens.value = 'full';
  frame.value.page = 'sidebar';
}

watch(
  [() => props.playing, ready, useIntroEnglish()],
  ([playing, loaded], _, cleanup) => {
    pointer.target = '';
    pointer.pressing = false;
    lens.value = 'full';
    if (playing && loaded) cleanup(playSteps(play()));
    else frame.value = { page: playing ? 'scan' : 'connections', download: 0 };
  },
  { immediate: true },
);
</script>

<template>
  <div ref="stage" class="stage">
    <div class="screen" :class="{ sidebar }" :style="camera" @transitionend="place">
      <div class="computer" :class="lens">
        <DemoWorkspace :scene="scene" :first-use="frame" local-only @ready="ready = true" />
      </div>
    </div>
    <DemoPointer :pointer="pointer" />
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  /* Keep the provisional desktop size inside the page until the first measurement. */
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: min(67.37cqi, 556px, 100svh - 106px);
}
.screen {
  position: relative;
  min-width: 0;
  max-height: 100%;
  overflow: hidden;
  border-radius: 20px;
  background: var(--bg-canvas);
  box-shadow:
    0 0 0 1px var(--brand-screen-border),
    var(--brand-screen-shadow);
}
.computer {
  display: flex;
  position: absolute;
  width: var(--width);
  height: var(--height);
  scale: var(--scale);
  transform-origin: top left;
}
.install {
  transform: translate(-11%, -16%) scale(1.22);
}
.batch {
  transform: translate(-3.5%, -5%) scale(1.07);
}
@container (width < 610px) {
  .stage {
    height: min(151.91cqi, 638px, 100svh - 106px);
  }
  .install {
    transform: translate(-2.5%, -2%) scale(1.05);
  }
  .batch {
    transform: translate(-1%, -1%) scale(1.02);
  }
}
@media (prefers-reduced-motion: no-preference) {
  .computer {
    transition: transform 540ms var(--ease-standard);
  }
  .sidebar {
    transition:
      width 620ms var(--ease-standard),
      height 620ms var(--ease-standard);
  }
  .sidebar .computer {
    transition: scale 620ms var(--ease-standard);
  }
}
</style>
