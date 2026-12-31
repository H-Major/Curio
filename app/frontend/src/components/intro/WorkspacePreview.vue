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
  <section id="preview" aria-labelledby="preview-title">
    <slot />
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
        <div
          :key="String(mobile)"
          class="display"
          :class="{ 'drawer-visible': mobile && scene.drawer, 'drawer-closing': scene.closingDrawer }"
          :style="{ zoom }"
        >
          <PhoneStatus v-if="mobile" class="phone-status" />
          <DemoWorkspace :scene="scene" :mobile="mobile" />
          <div v-if="mobile" class="home" />
        </div>
      </div>
      <DemoPointer :pointer="pointer" :dragging="scene.dragging" />
    </div>
    <div class="device-switch" role="group" :aria-label="tr('预览设备')">
      <button type="button" :aria-pressed="!mobile" @click="mobile = false">
        <Monitor :size="16" />{{ tr('桌面端') }}
      </button>
      <button type="button" :aria-pressed="mobile" @click="mobile = true">
        <Smartphone :size="16" />{{ tr('移动端') }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.device-switch {
  display: flex;
  width: fit-content;
  margin: 24px auto 0;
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
  margin: clamp(1.5rem, 4vw, 3rem) auto 0;
  position: relative;
  pointer-events: none;
  user-select: none;
}
.phone {
  --status-height: 56px;
  --home-height: 20px;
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
  position: relative;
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
.phone-status,
.home {
  position: relative;
  z-index: 3;
}
.handset .phone-status {
  height: var(--status-height);
}
.home {
  flex: none;
  width: 34%;
  height: calc(var(--home-height) - 16px);
  margin: 8px auto;
  border-radius: 10px;
  background: white;
}
.handset :deep(.drawer) {
  inset-block: calc(-1 * var(--status-height)) calc(-1 * var(--home-height));
  padding-block: var(--status-height) var(--home-height);
  box-shadow: none;
}
/* Extend the edge through the system areas, as in the workspace drawer. */
.handset :deep(.drawer::after) {
  content: '';
  position: absolute;
  inset-block: 0;
  left: calc(100% - 1px);
  width: 33px;
  background: var(--bg-sidebar);
  mask-image: linear-gradient(to right, black 1px, transparent);
}
.drawer-visible::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 1;
  background: rgb(0 0 0 / 55%);
}
@media (prefers-reduced-motion: no-preference) {
  .drawer-visible::before {
    animation: backdrop-in 180ms var(--drawer-slide) ease-out both;
  }
  .drawer-closing::before {
    animation: backdrop-in 150ms ease-in reverse both;
  }
  .display :deep(.feed),
  .display {
    animation: enter 280ms ease-out;
  }
}
@keyframes backdrop-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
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
