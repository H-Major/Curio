<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { Monitor, Smartphone } from 'lucide-vue-next';
import { useDisplayText } from '@/lib/displayText';
import DemoPointer from './DemoPointer.vue';
import PhoneStatus from './PhoneStatus.vue';
import DemoWorkspace from './DemoWorkspace.vue';
import { drawerSlideMs, usePreviewTour } from './previewTour';

const props = defineProps<{ sceneActive: boolean }>();
const tr = useDisplayText();
const mobile = ref(window.matchMedia?.('(width < 640px)').matches ?? false);
const stage = ref<HTMLElement>();
const device = ref<HTMLElement>();
const zoom = ref(1);
const { scene, pointer, place } = usePreviewTour(
  stage,
  () => props.sceneActive,
  () => (mobile.value ? 'mobile' : 'desktop'),
);
let observer: ResizeObserver | undefined;
onMounted(() => {
  if (!device.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) => {
    zoom.value = entry.contentRect.width / (mobile.value ? 390 : 1024);
    place();
  });
  observer.observe(device.value);
});
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <section id="preview" :aria-label="tr('前端与后端 Agent 跨设备联调搜索接口')">
    <div class="device-switch" role="group" :aria-label="tr('预览设备')">
      <button type="button" :aria-pressed="!mobile" @click="mobile = false">
        <Monitor :size="16" />{{ tr('桌面端') }}
      </button>
      <button type="button" :aria-pressed="mobile" @click="mobile = true">
        <Smartphone :size="16" />{{ tr('移动端') }}
      </button>
    </div>
    <div
      ref="stage"
      data-scene="preview"
      class="stage"
      :class="{ phone: mobile }"
      :style="{ '--drawer-slide': drawerSlideMs + 'ms' }"
      role="img"
      :aria-label="
        mobile
          ? tr('移动端从侧栏切到 Linux，查看后端验证接口并回信，再回到前端查看修复结果。')
          : tr('桌面端拖入后端会话提问，切到后端查看接口验证和回信，再回前端查看修复结果。')
      "
    >
      <div ref="device" class="device" :class="mobile ? 'handset' : 'computer'" inert>
        <div :key="String(mobile)" class="display" :style="{ zoom }">
          <PhoneStatus v-if="mobile" />
          <DemoWorkspace :scene="scene" :mobile="mobile" />
          <div v-if="mobile" class="home" />
        </div>
      </div>
      <DemoPointer :pointer="pointer" :dragging="scene.dragging" />
    </div>
  </section>
</template>

<style scoped>
.device-switch {
  display: flex;
  width: fit-content;
  margin: 0 auto 24px;
  gap: 2px;
  background: var(--brand-device-switch);
  border: 1px solid var(--brand-device-border);
  border-radius: 999px;
  padding: 4px;
}
.device-switch button {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 7px;
  min-height: 36px;
  min-width: 104px;
  border-radius: inherit;
  cursor: pointer;
  color: var(--brand-device-label);
  font-size: 14px;
  transition:
    background-color 180ms,
    color 180ms;
}
.device-switch button:hover {
  color: white;
}
.device-switch button[aria-pressed='true'] {
  color: white;
  background: var(--brand-device-selected);
}
.stage {
  width: min(1080px, 92%, max(480px, calc((100svh - 158px) * 1.62)));
  margin: auto;
  position: relative;
  pointer-events: none;
  user-select: none;
}
.phone {
  --drawer-reveal: 320ms;
  width: min(340px, 84%, max(200px, calc((100svh - 158px) * 0.478)));
}
@media (width < 640px) {
  .phone {
    width: min(380px, 92%, max(200px, calc((100svh - 96px) * 0.478)));
  }
}
.device {
  overflow: hidden;
  background: var(--bg-canvas);
  color: var(--text-primary);
}
.display {
  display: flex;
  flex-direction: column;
  height: 100%;
}
.computer {
  aspect-ratio: 1.62;
  border-radius: clamp(10px, 2vw, 18px);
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
@media (prefers-reduced-motion: no-preference) {
  .display :deep(.feed),
  .display {
    animation: enter 280ms ease-out;
  }
}
@keyframes enter {
  from {
    opacity: 0.25;
    transform: translateY(4px);
  }
}
@media (width < 820px) {
  .pointer:not(.touching) {
    scale: 0.8;
    transform-origin: top left;
  }
}
</style>
