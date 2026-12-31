<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { MousePointer2 } from 'lucide-vue-next';
import { useDisplayText } from '@/lib/displayText';
import ModelIcon from '../ui/ModelIcon.vue';
import { backend } from './conversation';
import DemoWorkspace from './DemoWorkspace.vue';
import { usePreviewTour } from './previewTour';

const props = defineProps<{ sceneActive: boolean }>();
const tr = useDisplayText();
const stage = ref<HTMLElement>();
const { scene, target, pressing, touching, position, place } = usePreviewTour(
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
          <div class="status">
            <span>9:41</span><span class="island" />
            <svg viewBox="0 0 78 16" fill="currentColor">
              <rect
                v-for="i in 4"
                :key="i"
                :x="(i - 1) * 5.5"
                :y="12 - i * 2.5"
                width="4"
                :height="4 + i * 2.5"
                rx="1"
              />
              <path
                d="M26 5a14 14 0 0 1 19 0l-2.1 2.2a11 11 0 0 0-14.8 0z M29.5 8.6a9 9 0 0 1 12 0l-2.1 2.2a6 6 0 0 0-7.8 0z M33 12.2a4 4 0 0 1 5 0l-2.5 2.7z"
              />
              <rect x="51" y="2" width="24" height="12" rx="4" />
            </svg>
          </div>
          <DemoWorkspace :scene="scene" mobile />
          <div class="home" />
        </div>
      </div>
      <span
        v-if="target"
        class="pointer"
        :style="position"
        :class="{ pressing, touching, dragging: scene.dragging }"
      >
        <span v-if="scene.dragging" class="drag-label">
          <ModelIcon :model="backend.model" :size="17" />
          <span class="truncate">{{ tr(backend.title) }}</span>
        </span>
        <MousePointer2 v-if="!touching" :size="25" class="fill-white stroke-black drop-shadow-md" />
      </span>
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
.status {
  display: grid;
  grid-template-columns: 1fr 26% 1fr;
  align-items: center;
  justify-items: center;
  height: 56px;
  flex-shrink: 0;
  font-size: 17px;
  font-weight: 600;
}
.status svg {
  width: 72px;
}
.island {
  width: 100%;
  height: 32px;
  border-radius: 999px;
  background: black;
}
.home {
  width: 34%;
  height: 4px;
  margin: 8px auto;
  border-radius: 10px;
  background: white;
}
.pointer {
  position: absolute;
  translate: -4px -4px;
  transition:
    left 0.44s ease-in-out,
    top 0.44s ease-in-out,
    scale 0.16s;
}
.dragging {
  transition:
    left 1.3s cubic-bezier(0.22, 0.65, 0.3, 1),
    top 1.3s cubic-bezier(0.58, 0.08, 0.45, 1);
}
/* Match the untinted session ghost in BranchTreeNode and its 8 px drag hotspot. */
.drag-label {
  position: absolute;
  left: -4px;
  top: 4px;
  translate: 0 -50%;
  width: max-content;
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: min(20rem, 80vw);
  padding: 10px 18px;
  border-radius: 16px;
  background: linear-gradient(
    105deg,
    color-mix(in srgb, var(--text-muted) 35%, var(--bg-surface) 50%),
    color-mix(in srgb, var(--text-muted) 15%, var(--bg-surface) 55%)
  );
  mask:
    linear-gradient(to right, transparent, black 18px, black calc(100% - 18px), transparent),
    linear-gradient(transparent, black 10px, black calc(100% - 10px), transparent);
  mask-composite: intersect;
  color: var(--text-primary);
  font-size: 14px;
  line-height: 20px;
  font-weight: 500;
}
.touching {
  width: 22px;
  height: 22px;
  translate: -50% -50%;
  border: 1px solid white;
  border-radius: 50%;
  background: #ffffff40;
  opacity: 0;
  transition:
    opacity 0.16s,
    scale 0.16s;
}
.pressing {
  scale: 0.78;
  opacity: 1;
}
.pressing::after {
  content: '';
  position: absolute;
  inset: -10px;
  border: 2px solid #ffffffaa;
  border-radius: 50%;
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
