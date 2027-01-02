<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useDisplayText } from '@/lib/displayText';
import { initialScene } from './previewTour';
import { pagination } from './conversation';
import DemoWorkspace from './DemoWorkspace.vue';
import DemoPointer from './DemoPointer.vue';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer, useCameraWidth } from './tour';

const props = defineProps<{ playing: boolean }>();
const tr = useDisplayText();
const ready = ref(false);
const chat = computed(() => ({
  ...initialScene(),
  asked: true,
  sent: true,
  replied: true,
  read: true,
  done: true,
  acknowledgment: tr('好的，我来确认一下。'),
  result: tr(pagination.frontend.result),
}));
const stage = ref<HTMLElement>();
const width = useCameraWidth(stage);
const scale = computed(() => Math.min(1, (width.value * 0.92) / 660));
const { pointer, click } = useTourPointer(stage);
const tab = ref<'files' | 'terminal' | 'git' | 'materials'>('files');
const opened = ref(false);
const command = ref('');
const passed = ref(false);
const diff = ref(false);
const referenced = ref(false);

function* play() {
  yield 1150;
  yield* click('code');
  opened.value = true;
  pointer.target = '';
  yield 2400;
  yield* click('terminal');
  tab.value = 'terminal';
  yield 500;
  for (const letter of 'pnpm vitest run search --reporter=verbose') {
    command.value += letter;
    yield 52;
  }
  yield 500;
  passed.value = true;
  yield 2500;
  yield* click('git');
  tab.value = 'git';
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
  [() => props.playing && ready.value, useIntroEnglish()],
  ([playing], _, cleanup) => {
    pointer.target = '';
    pointer.pressing = false;
    tab.value = 'files';
    opened.value = !playing;
    command.value = '';
    passed.value = false;
    diff.value = false;
    referenced.value = false;
    if (playing) cleanup(playSteps(play()));
  },
  { immediate: true },
);
</script>

<template>
  <div ref="stage" class="stage" :style="{ maxHeight: 670 * scale + 'px' }">
    <div class="computer" :style="{ scale, top: 18 * scale + 'px' }">
      <DemoWorkspace
        :scene="chat"
        paging
        :tools="{ playing, tab, opened, command, passed, diff, referenced }"
        @ready="ready = true"
      />
    </div>
    <DemoPointer :pointer="pointer" />
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  height: clamp(460px, 100svh - 115px, 632px);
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

@container (width < 850px) {
  .stage {
    mask-image: linear-gradient(black 86%, transparent);
  }
}
</style>
