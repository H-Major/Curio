<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import PreviewSwitch from './shared/PreviewSwitch.vue';
import { useDisplayText } from '@/lib/displayText';
import DemoPointer from './DemoPointer.vue';
import PhoneStatus from './PhoneStatus.vue';
import DemoWorkspace from './DemoWorkspace.vue';
import { usePreviewTour } from './previewTour';

const props = defineProps<{ sceneActive: boolean; controlsAbove?: boolean }>();
const tr = useDisplayText();
const mobile = defineModel<boolean>('mobile', { default: false });
const ready = ref(false);
watch(mobile, () => (ready.value = false));
const stage = ref<HTMLElement>();
const device = ref<HTMLElement>();
const scale = ref(1);
const { scene, pointer, place } = usePreviewTour(
  stage,
  () => props.sceneActive && ready.value,
  () => (mobile.value ? 'mobile' : 'desktop'),
);
let observer: ResizeObserver | undefined;
onMounted(() => {
  if (!device.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) => {
    if (!entry.contentRect.width) return;
    scale.value = entry.contentRect.width / (mobile.value ? 390 : 1280);
    place();
  });
  observer.observe(device.value);
});
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <section
    id="preview"
    :aria-labelledby="controlsAbove ? undefined : 'preview-title'"
    :aria-label="controlsAbove ? tr('实机预览') : undefined"
  >
    <PreviewSwitch v-if="controlsAbove" v-model="mobile" />
    <slot v-else />
    <div
      ref="stage"
      data-scene="preview"
      class="stage"
      :class="{ phone: mobile }"
      role="img"
      :aria-label="
        mobile
          ? tr('移动端从侧栏切到 Linux，查看后端验证接口并回信，再回到前端查看修复结果。')
          : tr('桌面端拖入后端会话提问，切到后端查看接口验证和回信，再回前端查看修复结果。')
      "
    >
      <div ref="device" class="device" :class="mobile ? 'handset' : 'computer'" inert>
        <div :key="String(mobile)" class="display" :style="{ '--preview-scale': scale }">
          <PhoneStatus v-if="mobile" class="phone-status" />
          <DemoWorkspace :scene="scene" :mobile="mobile" @ready="ready = true" />
          <div v-if="mobile" class="home" />
        </div>
      </div>
      <DemoPointer :pointer="pointer" :dragging="scene.dragging" />
    </div>
    <PreviewSwitch v-if="!controlsAbove" v-model="mobile" class="mt-6" />
  </section>
</template>

<style scoped>
.device-switch + .stage {
  margin-top: 24px;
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
  width: calc(100% / var(--preview-scale));
  height: calc(100% / var(--preview-scale));
  transform-origin: top left;
  scale: var(--preview-scale);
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
  position: absolute;
  width: 100%;
  z-index: 3;
}
.handset .phone-status {
  height: var(--status-height);
}
.home {
  bottom: 0;
  left: 33%;
  width: 34%;
  height: calc(var(--home-height) - 16px);
  margin: 8px auto;
  border-radius: 10px;
  background: white;
}
@media (width < 820px) {
  .pointer:not(.touching) {
    scale: 0.8;
    transform-origin: top left;
  }
}
</style>
