<script setup lang="ts">
import { ref, watch } from 'vue';
import DemoPointer from './DemoPointer.vue';
import DemoWorkspace from './DemoWorkspace.vue';
import PhoneStatus from './PhoneStatus.vue';
import { initialScene } from './previewTour';
import { playSteps, useTourPointer } from './tour';
import { useIntroEnglish } from './language';

const props = defineProps<{ playing: boolean }>();
const stage = ref<HTMLElement>();
const host = ref('');
const scene = ref(initialScene());
const { pointer, click } = useTourPointer(stage);
const phoneFocus = ref(false);

function* play() {
  yield 750;
  yield* click('mac');
  host.value = 'MacBook Pro';
  yield 1200;
  yield* click('linux');
  host.value = 'Linux';
  yield 1450;
  pointer.target = '';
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
  yield* click('all');
  host.value = '';
  pointer.target = '';
}

watch(
  [() => props.playing, useIntroEnglish()],
  ([playing], _, cleanup) => {
    host.value = '';
    pointer.target = '';
    pointer.pressing = false;
    phoneFocus.value = false;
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
        <DemoWorkspace :scene="scene" :host="host" />
      </div>
    </div>
    <div class="handset">
      <PhoneStatus />
      <DemoWorkspace :scene="scene" mobile />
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
  position: absolute;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
  height: 760px;
}
.computer {
  top: 22px;
  left: 8%;
  width: 66%;
  min-width: 530px;
  border: 1px solid var(--brand-screen-border);
  border-radius: 20px;
  box-shadow: var(--brand-screen-shadow);
}
.computer :deep(.workspace) {
  zoom: 1.12;
}
.computer :deep(.pane) {
  opacity: 0.58;
  mask-image: linear-gradient(105deg, black 15%, transparent 80%);
}
.handset {
  top: 74px;
  right: 8%;
  width: 331px;
  border-radius: 49px;
  border: 7px solid var(--brand-phone-frame);
  box-shadow: var(--brand-phone-shadow);
}
.handset :deep(.drawer) {
  width: 90%;
}
@media (prefers-reduced-motion: no-preference) {
  .handset {
    transition: right 550ms var(--ease-standard);
  }
  .devices :deep(.feed) {
    animation: reveal 300ms ease-out;
  }
}
@keyframes reveal {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
}
@container (width < 860px) {
  .computer {
    left: 5%;
  }
  .computer :deep(.workspace) {
    zoom: 0.96;
  }
  .handset {
    right: 5%;
    zoom: 0.87;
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
    mask-image: linear-gradient(to right, black 66%, transparent);
  }
  .computer {
    left: 4%;
  }
  .computer :deep(.workspace) {
    zoom: 0.82;
  }
  .computer :deep(.hosts) {
    padding-inline: 20px 4px;
    gap: 2px;
  }
  .computer :deep(.hosts > span) {
    padding-inline: 6px;
  }
  .handset {
    top: 164px;
    right: -10%;
    zoom: 0.83;
  }
  .focus .handset {
    right: 4%;
  }
}
@container (width < 460px) {
  .computer :deep(.hosts) {
    zoom: 0.9;
  }
  .computer :deep(.projects) {
    mask-image: linear-gradient(to right, black 38cqi, transparent 57cqi);
  }
  .handset {
    right: calc(64cqi - 331px);
    zoom: 0.78;
  }
}
</style>
