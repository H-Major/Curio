<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import {
  BatteryFull,
  Monitor,
  Pause,
  Play,
  RotateCcw,
  Signal,
  Smartphone,
  Wifi,
} from 'lucide-vue-next';
import DemoWorkspace from './DemoWorkspace.vue';
import type { IntroFeature } from './FeatureShowcase.vue';

const motion = defineModel<boolean>('motion', { default: true });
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
function openFeature(feature: IntroFeature) {
  workspace.value?.openFeature(feature);
}
defineExpose({ openAccessExample, openFeature });
</script>

<template>
  <section id="preview" class="preview" aria-label="Curio 工作区交互预览">
    <div class="frame" :class="{ handheld: phone }">
      <div class="toolbar">
        <span v-if="!phone" class="lights" aria-hidden="true" />
        <button
          class="motion"
          :title="motion ? '关闭页面动画' : '开启页面动画'"
          :aria-label="motion ? '关闭页面动画' : '开启页面动画'"
          @click="motion = !motion"
        >
          <Pause v-if="motion" :size="15" />
          <Play v-else :size="15" />
          <span>{{ motion ? '关闭动画' : '开启动画' }}</span>
        </button>
        <div class="devices" role="group" aria-label="预览设备">
          <button :aria-pressed="!phone" @click="phone = false">
            <Monitor :size="16" />网页端
          </button>
          <button :aria-pressed="phone" @click="phone = true">
            <Smartphone :size="16" />移动端
          </button>
        </div>
        <button class="reset" title="重置预览" aria-label="重置预览" @click="revision++">
          <RotateCcw :size="16" />
          <span>重置预览</span>
        </button>
      </div>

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
    <p class="relative mt-7 px-5 text-center text-sm leading-relaxed text-balance text-zinc-400">
      交互预览使用示例数据。{{
        phone ? '点左上角菜单，切换示例项目。' : '点示例回答中带下划线的文字，查看分支。'
      }}
    </p>
  </section>
</template>

<style scoped>
.preview {
  --width: min(1060px, 92%);
  position: relative;
}
.frame {
  width: var(--width);
  margin-inline: auto;
}
.frame:not(.handheld) {
  border-radius: 20px;
  border: 1px solid var(--brand-screen-border);
  box-shadow: var(--brand-screen-shadow);
  overflow: hidden;
}
.toolbar,
.devices,
.toolbar button {
  display: flex;
  justify-content: center;
  align-items: center;
}
.toolbar {
  position: relative;
  height: 52px;
  background: var(--brand-toolbar);
  border-bottom: 1px solid var(--brand-panel-border);
}
.handheld .toolbar {
  max-width: 420px;
  margin: 0 auto 1.5rem;
  border: none;
  background: transparent;
}
.lights {
  position: absolute;
  left: 36px;
  width: 11px;
  height: 11px;
  border-radius: 50%;
  background: var(--brand-window-light);
  box-shadow: var(--brand-window-lights);
}
.toolbar button {
  gap: 0.375rem;
  color: var(--brand-device-label);
  cursor: pointer;
  transition:
    color 0.18s,
    background-color 0.18s;
}
.toolbar button:is(:hover, [aria-pressed='true']) {
  color: white;
}
.motion,
.reset {
  position: absolute;
  height: 38px;
  min-width: 38px;
  border-radius: 20px;
  font-size: 0.8125rem;
  padding-inline: 0.65rem;
  right: 8px;
}
.motion {
  left: 82px;
  right: auto;
}
.handheld .motion {
  left: 0;
}
.handheld :is(.motion, .reset) span {
  display: none;
}
.motion:hover,
.reset:hover {
  background: var(--brand-device-border);
}
.devices {
  border-radius: 999px;
  padding: 3px;
  background: var(--brand-device-switch);
  border: 1px solid var(--brand-device-border);
}
.devices button {
  min-height: 29px;
  padding-inline: 0.875rem;
  font-size: 0.8125rem;
  border-radius: inherit;
}
.devices button[aria-pressed='true'] {
  background: var(--brand-device-selected);
}
.screen,
.display {
  display: flex;
  flex-direction: column;
}
.screen {
  aspect-ratio: 1024 / 600;
  margin: auto;
  background: var(--bg-canvas);
  overflow: hidden;
}
.display {
  min-height: 0;
  flex: 1;
}
/* iPhone 16 Pro body proportions, with a 402-point portrait workspace. */
.phone {
  width: min(314px, 94%);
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
@media (prefers-reduced-motion: reduce) {
  .toolbar .motion {
    display: none;
  }
}
@media (width < 700px) {
  .devices button {
    min-height: 36px;
    padding-inline: 0.65rem;
  }
  .lights,
  .toolbar :is(.motion, .reset) span {
    display: none;
  }
  .motion {
    left: 0;
  }
  .reset {
    right: 0;
  }
  .toolbar .motion,
  .toolbar .reset {
    width: 44px;
    height: 44px;
  }
}
</style>
