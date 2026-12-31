<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import DemoPointer from './DemoPointer.vue';
import PhoneStatus from './PhoneStatus.vue';
import { useDisplayText } from '@/lib/displayText';
import DemoWorkspace from './DemoWorkspace.vue';
import { usePreviewTour } from './previewTour';

const props = defineProps<{ sceneActive: boolean }>();
const tr = useDisplayText();
const stage = ref<HTMLElement>();
const { scene, pointer, place } = usePreviewTour(
  stage,
  () => props.sceneActive,
);
let observer: ResizeObserver | undefined;
onMounted(() => {
  if (!stage.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver((entries) => {
    for (const { target, contentRect } of entries) {
      const mobile = target.classList.contains('handset');
      const screen = target.firstElementChild as HTMLElement;
      screen.style.zoom = String(contentRect.width / (mobile ? 390 : 1024));
    }
    place();
  });
  for (const screen of stage.value.querySelectorAll('.device')) observer.observe(screen);
});
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <section id="preview" role="img" :aria-label="tr('前端与后端 Agent 跨设备联调搜索接口')">
    <div ref="stage" data-scene="preview" class="stage" inert>
      <div class="device computer">
        <div class="display">
          <DemoWorkspace :scene="scene" />
        </div>
      </div>
      <div class="device handset">
        <div class="display">
          <PhoneStatus />
          <DemoWorkspace :scene="scene" mobile />
          <div class="home" />
        </div>
      </div>
      <DemoPointer :pointer="pointer" :dragging="scene.dragging" />
    </div>
  </section>
</template>

<style scoped>
.stage {
  width: min(1200px, 94%, max(760px, calc(207svh - 235px)));
  margin: auto;
  display: grid;
  grid-template-columns: 76% 22.5%;
  justify-content: space-between;
  align-items: center;
  position: relative;
  pointer-events: none;
  user-select: none;
}
.device {
  overflow: hidden;
  background: var(--bg-canvas);
  color: var(--text-primary);
  min-width: 0;
}
.display {
  display: flex;
  flex-direction: column;
  height: 100%;
}
.computer {
  aspect-ratio: 1.62;
  border-radius: 18px;
  border: 1px solid var(--brand-screen-border);
  box-shadow: var(--brand-screen-shadow);
}
.handset {
  aspect-ratio: 71.5 / 149.6;
  border: clamp(4px, 0.48vw, 7px) solid var(--brand-phone-frame);
  border-radius: 15% / 7.2%;
  box-shadow: var(--brand-phone-shadow);
}
.home {
  width: 34%;
  height: 4px;
  margin: 8px auto;
  border-radius: 10px;
  background: white;
}
@media (width < 820px) {
  .stage {
    width: min(94%, 510px, max(236px, calc((100svh - 132px) / 1.83)));
    grid-template-columns: 100%;
    gap: 14px;
  }
  .computer {
    border-radius: 10px;
  }
  .handset {
    width: 57%;
    justify-self: center;
  }
  .pointer:not(.touching) {
    scale: 0.8;
    transform-origin: top left;
  }
}
</style>
