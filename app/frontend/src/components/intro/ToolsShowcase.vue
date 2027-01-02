<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { locateControl } from '@/demo/targets';
import { initialScene } from './previewTour';
import DemoWorkspace from './DemoWorkspace.vue';
import DemoPointer from './DemoPointer.vue';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer, useCameraWidth } from './tour';

const props = defineProps<{ playing: boolean }>();
const ready = ref(false);
const chat = initialScene();
const stage = ref<HTMLElement>();
const width = useCameraWidth(stage);
// Keep the desktop workspace mounted. Its narrow tool pane shows the tree
// and editor in sequence instead of shrinking both into a phone-width shot.
const narrow = computed(() => width.value < 690);
const scale = computed(() =>
  narrow.value ? Math.min(1.12, width.value / 370) : Math.min(1, (width.value * 0.92) / 660),
);
const { pointer, click } = useTourPointer(stage);
const tab = ref<'files' | 'terminal' | 'git' | 'materials'>('files');
const opened = ref(false);
const command = ref('');
const passed = ref(false);
const diff = ref(false);
const referenced = ref(false);

function* play() {
  // The file tree loads after the frame signals readiness.
  for (let i = 0; i < 100; i++) {
    if (stage.value && locateControl(stage.value, 'code', false)?.clientWidth) break;
    yield 100;
  }
  yield 1500;
  yield* click('code');
  opened.value = true;
  pointer.target = '';
  yield 3000;
  yield* click('terminal');
  tab.value = 'terminal';
  pointer.target = '';
  yield 500;
  for (const letter of 'pnpm test oxygen') {
    command.value += letter;
    yield 88;
  }
  yield 500;
  passed.value = true;
  yield 3200;
  yield* click('git');
  tab.value = 'git';
  pointer.target = '';
  yield 1750;
  yield* click('change');
  diff.value = true;
  pointer.target = '';
  yield 3000;
  yield* click('materials');
  tab.value = 'materials';
  pointer.target = '';
  yield 1200;
  yield* click('reference');
  referenced.value = true;
  yield 400;
  pointer.target = '';
  yield 2200;
  yield* click('files');
  pointer.target = '';
  tab.value = 'files';
}

watch(
  [() => props.playing, ready, useIntroEnglish()],
  ([playing, loaded], _, cleanup) => {
    pointer.target = '';
    pointer.pressing = false;
    tab.value = 'files';
    opened.value = !playing;
    command.value = '';
    passed.value = false;
    diff.value = false;
    referenced.value = false;
    if (playing && loaded) cleanup(playSteps(play()));
  },
  { immediate: true },
);
</script>

<template>
  <div ref="stage" class="stage" :class="{ narrow }" :style="{ maxHeight: 670 * scale + 'px' }">
    <div class="computer" :style="{ scale, top: 18 * scale + 'px' }">
      <DemoWorkspace
        :scene="chat"
        story="tools"
        :tools="{ playing, narrow, tab, opened, command, passed, diff, referenced }"
        @ready="ready = true"
      />
    </div>
    <DemoPointer :pointer="pointer" />
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  height: clamp(490px, 100svh - 280px, 632px);
  overflow: hidden;
  mask-image:
    linear-gradient(to right, transparent, black 24%), linear-gradient(black 83%, transparent);
  mask-composite: intersect;
}
.computer {
  display: flex;
  position: absolute;
  transform-origin: top right;
  right: 4%;
  width: 1480px;
  height: 690px;
  overflow: hidden;
  background: var(--bg-canvas);
  border: 1px solid var(--brand-screen-border);
  border-radius: 20px;
  box-shadow: var(--brand-screen-shadow);
}

.narrow .computer {
  right: 2%;
}
.narrow {
  height: min(590px, 100svh - 130px);
}
@container (width < 850px) {
  .stage {
    mask-image: linear-gradient(black 86%, transparent);
  }
}
</style>
