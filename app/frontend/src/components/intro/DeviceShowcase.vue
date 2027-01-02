<script setup lang="ts">
import { ref, watch } from 'vue';
import DemoPointer from './DemoPointer.vue';
import DemoWorkspace from './DemoWorkspace.vue';
import PhoneStatus from './PhoneStatus.vue';
import { initialScene } from './previewTour';
import { playSteps, useTourPointer } from './tour';
import { useIntroEnglish } from './language';

const props = defineProps<{ playing: boolean }>();
const ready = ref(0);
const stage = ref<HTMLElement>();
const host = ref('');
const desktop = ref(initialScene());
const scene = ref(initialScene());
const { pointer, click } = useTourPointer(stage);
const phoneFocus = ref(false);

function* chooseDesktop(target: 'mac' | 'linux' | 'all', name: string) {
  yield* click('picker');
  desktop.value.menu = true;
  yield 400;
  yield* click(target);
  desktop.value.menu = false;
  host.value = name;
  pointer.target = '';
}

function* play() {
  yield 750;
  yield* chooseDesktop('mac', 'MacBook Pro');
  yield 1200;
  yield* chooseDesktop('linux', 'Linux');
  yield 1450;
  phoneFocus.value = true;
  yield 700;
  yield* click('picker', true);
  scene.value.menu = true;
  yield 1400;
  yield* click('linux', true);
  scene.value.filtered = true;
  scene.value.linux = true;
  scene.value.menu = false;
  yield 1500;
  phoneFocus.value = false;
  yield 650;
  yield* chooseDesktop('all', '');
}

watch(
  [() => props.playing && ready.value === 2, useIntroEnglish()],
  ([playing], _, cleanup) => {
    host.value = '';
    pointer.target = '';
    pointer.pressing = false;
    phoneFocus.value = false;
    desktop.value = initialScene();
    scene.value = { ...initialScene(), drawer: true, filtered: !playing, linux: !playing };
    if (playing) cleanup(playSteps(play()));
  },
  { immediate: true },
);
</script>

<template>
  <div ref="stage" class="devices" :class="{ focus: phoneFocus }">
    <div class="computer-crop">
      <div class="computer">
        <DemoWorkspace story="devices" :scene="desktop" :host="host" @ready="ready++" />
      </div>
    </div>
    <div class="handset">
      <PhoneStatus class="absolute inset-x-0 top-0 z-10" />
      <DemoWorkspace story="devices" :scene="scene" mobile @ready="ready++" />
    </div>
    <DemoPointer :pointer="pointer" />
  </div>
</template>

<style scoped>
.devices {
  position: relative;
  height: clamp(390px, 51cqi, 490px);
  overflow: hidden;
  mask-image: linear-gradient(transparent, black 14px, black 75%, transparent);
}
.computer,
.handset {
  --preview-scale: 1;
  scale: var(--preview-scale);
  position: absolute;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
  height: 760px;
}
.computer {
  transform-origin: top left;
  top: calc(22px * var(--preview-scale));
  left: 8%;
  width: 1024px;
  min-width: 0;
  border: 1px solid var(--brand-screen-border);
  border-radius: 20px;
  box-shadow: var(--brand-screen-shadow);
}
.handset {
  transform-origin: top right;
  top: calc(74px * var(--preview-scale));
  right: 8%;
  width: 331px;
  border-radius: 49px;
  border: 7px solid var(--brand-phone-frame);
  box-shadow: var(--brand-phone-shadow);
}
@media (prefers-reduced-motion: no-preference) {
  .handset {
    transition:
      top 550ms var(--ease-standard),
      right 550ms var(--ease-standard);
  }
}
@container (width < 860px) {
  .computer {
    left: 5%;
  }
  .handset {
    right: 5%;
    --preview-scale: 0.87;
  }
}
@container (width < 640px) {
  .devices {
    height: 440px;
  }
  /* Fade the crop, keeping the bezel outside the screen border visible. */
  .computer-crop {
    position: absolute;
    inset: 0;
    mask-image: linear-gradient(to right, black max(66%, 260px), transparent);
  }
  .computer {
    --preview-scale: 0.8;
    left: 4%;
  }
  .handset {
    /* Leave the computer's open device menu above the phone. */
    top: 228px;
    right: -10%;
    --preview-scale: 0.83;
  }
  .focus .handset {
    top: calc(116px * var(--preview-scale));
    right: 4%;
  }
}
@container (width < 460px) {
  .handset {
    --preview-scale: 0.78;
    right: calc(64cqi - 331px * var(--preview-scale));
  }
}
</style>
