<script setup lang="ts">
import { ref } from 'vue';
import DemoPointer from './DemoPointer.vue';
import DemoWorkspace from './DemoWorkspace.vue';
import { usePreviewTour } from './previewTour';

const props = defineProps<{ playing: boolean }>();
const stage = ref<HTMLElement>();
const { scene, pointer } = usePreviewTour(
  stage,
  () => props.playing,
  () => 'paging',
);
</script>

<template>
  <div ref="stage" class="exchange">
    <div class="screen-crop">
      <div
        class="computer"
        :class="{
          follow: !scene.selectingChat && (scene.dragging || scene.reference || scene.asked),
          dragging: scene.dragging,
        }"
      >
        <DemoWorkspace :scene="scene" paging />
      </div>
    </div>
    <DemoPointer :pointer="pointer" :dragging="scene.dragging" />
  </div>
</template>

<style scoped>
.exchange {
  position: relative;
  --gutter: 7cqi;
  margin-inline: var(--gutter);
}
.screen-crop {
  /* Include the frame in the fade without moving the pointer's origin. */
  margin-inline: calc(-1 * var(--gutter));
  padding: 10px var(--gutter);
  mask-image: linear-gradient(transparent 39px, #0002 47px, black 74px);
}
.computer {
  height: clamp(450px, 100svh - 108px, 600px);
  display: flex;
  overflow: hidden;
  border: 1px solid var(--brand-screen-border);
  border-radius: 20px;
  background: var(--bg-canvas);
  box-shadow: var(--brand-screen-shadow);
}
.computer :deep(.workspace) {
  min-width: 0;
}
.computer :deep(.pane) {
  padding-inline: 2%;
}
.computer :deep(.feed) {
  display: flex;
  flex-direction: column;
  justify-content: safe center;
}
.computer :deep(.feed > *) {
  flex-shrink: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .computer :deep(.feed) {
    animation: focus-chat 320ms ease-out;
  }
}
@keyframes focus-chat {
  from {
    opacity: 0.2;
    transform: translateY(8px);
  }
}
@container (width < 800px) {
  .exchange {
    --gutter: 4cqi;
  }
  .computer :deep(.workspace) {
    zoom: 0.86;
  }
}
@container (width < 650px) {
  .screen-crop {
    overflow: hidden;
    padding-right: 0;
    mask-image: linear-gradient(transparent 34px, #0002 41px, black 67px);
  }
  .computer {
    /* Crop the right bezel without pushing the send button off screen. */
    margin-right: -28px;
    padding-right: 28px;
  }
  .computer :deep(.workspace) {
    zoom: 0.9;
  }
  .computer :deep(.hosts) {
    padding-inline: 2px;
    gap: 0;
  }
  .computer :deep(.hosts > span) {
    padding-inline: 5px;
  }
  .computer :deep(.rail) {
    width: 225px;
    padding-inline: 8px;
  }
  @media (prefers-reduced-motion: no-preference) {
    .exchange {
      --rail-slide-ms: 340;
    }
    .computer :deep(.rail) {
      transition: margin-left calc(var(--rail-slide-ms) * 1ms) var(--ease-standard);
    }
    .dragging :deep(.rail) {
      transition-duration: calc(var(--rail-slide-ms) * 0.5ms);
    }
  }
  .follow :deep(.rail) {
    margin-left: -225px;
  }
  .computer :deep(.pane) {
    min-width: 100%;
    padding-inline: 0 var(--gutter);
  }
  .exchange :deep(.pointer) {
    scale: 0.85;
    transform-origin: top left;
  }
}
@container (width < 410px) {
  .computer :deep(.hosts) {
    zoom: 0.86;
  }
}
@container (width < 365px) {
  .computer :deep(.workspace) {
    zoom: 0.81;
  }
}
</style>
