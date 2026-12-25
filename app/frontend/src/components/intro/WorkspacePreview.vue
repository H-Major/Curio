<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { BatteryFull, Monitor, RotateCcw, Signal, Smartphone, Wifi } from 'lucide-vue-next';
import BrandWave from './BrandWave.vue';
import DemoWorkspace from './DemoWorkspace.vue';

const phone = ref(window.matchMedia?.('(width < 960px)')?.matches ?? false);
const screen = ref<HTMLElement>();
const desktopZoom = ref(1);
let observer: ResizeObserver | undefined;

// 设备选择决定布局。宿主页较窄时，按比例缩放完整的桌面预览。
onMounted(() => {
  if (!screen.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) => {
    desktopZoom.value = Math.min(1, entry.contentRect.width / 960);
  });
  observer.observe(screen.value);
});
onBeforeUnmount(() => observer?.disconnect());

const revision = ref(0);
const workspace = ref<InstanceType<typeof DemoWorkspace>>();
function openAccessExample(mobile: boolean) {
  phone.value = mobile;
  workspace.value?.openAccessExample(mobile);
}
function openFeature(
  feature: 'directory' | 'files' | 'terminal' | 'voice' | 'panorama' | 'tabs',
) {
  workspace.value?.openFeature(feature);
}
defineExpose({ openAccessExample, openFeature });
</script>

<template>
  <section id="preview" class="preview" aria-label="Curio 工作区交互预览">
    <div class="toolbar">
      <div class="devices" role="group" aria-label="预览设备">
        <button :aria-pressed="!phone" @click="phone = false"><Monitor :size="16" />网页端</button>
        <button :aria-pressed="phone" @click="phone = true"><Smartphone :size="16" />移动端</button>
      </div>
      <button
        class="absolute right-0 justify-center min-w-9 text-sm"
        title="重置预览"
        aria-label="重置预览"
        @click="revision++"
      >
        <RotateCcw :size="16" /><span class="hidden sm:inline">重置预览</span>
      </button>
    </div>

    <div class="stage">
      <BrandWave />

      <div ref="screen" class="screen" :class="{ phone }">
        <div class="display" :style="{ zoom: phone ? 0.75 : desktopZoom }">
          <div v-if="phone" class="status" aria-hidden="true">
            9:41
            <span class="flex items-center gap-1">
              <Signal :size="17" /><Wifi :size="17" /><BatteryFull :size="22" />
            </span>
          </div>
          <DemoWorkspace ref="workspace" :key="revision" :mobile="phone" />
        </div>
      </div>
    </div>
    <p class="relative mt-6 px-5 text-center text-sm leading-relaxed text-balance text-zinc-400">
      {{
        phone
          ? '点左上角菜单切换开发项目体验文件编辑与终端，点麦克风体验语音'
          : '点原文下划线看分支，也可切换开发项目编辑文件、试跑终端或体验语音'
      }}。<br class="sm:hidden" />预览使用预设数据，不会调用真实服务。
    </p>
  </section>
</template>

<style scoped>
.preview {
  --width: min(1024px, 92%);
  scroll-margin-top: 5.5rem;
  overflow: clip;
  padding-block: 5px;
}
.toolbar,
.devices,
.toolbar button {
  display: flex;
  align-items: center;
}
.toolbar {
  position: relative;
  z-index: 1;
  justify-content: center;
  width: var(--width);
  margin: 0 auto 1.625rem;
}
.toolbar button {
  gap: 0.5rem;
  min-height: 44px;
  color: var(--brand-device-label);
  font-weight: 500;
  cursor: pointer;
}
.toolbar button:is(:hover, [aria-pressed='true']) {
  color: white;
}
.devices {
  border-radius: 999px;
  padding: 4px;
  background: var(--brand-device-switch);
  border: 1px solid var(--brand-device-border);
}
.devices button {
  min-height: 34px;
  padding-inline: 0.875rem;
  font-size: 0.875rem;
  border-radius: inherit;
}
.devices button[aria-pressed='true'] {
  background: var(--brand-device-selected);
}
.stage {
  position: relative;
  isolation: isolate;
}
.screen,
.display {
  display: flex;
  flex-direction: column;
}
.screen {
  width: var(--width);
  aspect-ratio: 1024 / 600;
  margin: auto;
  background: var(--bg-canvas);
  border-radius: 18px;
  border: 1px solid var(--brand-screen-border);
  box-shadow: var(--brand-screen-shadow);
  overflow: hidden;
}
.display {
  min-height: 0;
  flex: 1;
}
/* iPhone 16 Pro body proportions, with a 402-point portrait workspace. */
.phone {
  width: min(314px, 89%);
  aspect-ratio: 71.5 / 149.6;
  border: 7px solid var(--brand-phone-frame);
  border-radius: 48px;
  box-shadow: var(--brand-phone-shadow);
}
.status {
  position: relative;
  display: flex;
  height: 56px;
  flex-shrink: 0;
  align-items: center;
  justify-content: space-between;
  padding: 0 9% 0 13%;
  font-weight: 600;
}
.status::after {
  content: '';
  position: absolute;
  left: 50%;
  transform: translateX(-50%);
  height: 34px;
  width: 31%;
  border-radius: 40px;
  background: black;
}
.phone::after {
  content: '';
  width: 34%;
  height: 4px;
  margin: 0 auto 7px;
  border-radius: 10px;
  background: white;
}
@media (max-width: 700px) {
  .devices button {
    min-height: 40px;
  }
}
</style>
