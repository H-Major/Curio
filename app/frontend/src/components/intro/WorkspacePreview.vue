<script setup lang="ts">
import { onUnmounted, ref } from 'vue';
import { BatteryFull, Monitor, RotateCcw, Signal, Smartphone, Wifi } from 'lucide-vue-next';
import DemoWorkspace from './DemoWorkspace.vue';

const narrow = window.matchMedia('(max-width: 700px)');
const compact = ref(narrow.matches);
const phone = ref(compact.value);
const revision = ref(0);
function selectDevice(mobile: boolean) {
  phone.value = mobile;
}
defineExpose({ selectDevice });
function resize() {
  compact.value = narrow.matches;
}
narrow.addEventListener('change', resize);
onUnmounted(() => narrow.removeEventListener('change', resize));
</script>

<template>
  <section id="preview" class="preview" aria-label="Curio 工作区交互预览">
    <div class="toolbar">
      <div class="devices" role="group" aria-label="预览设备">
        <button :aria-pressed="!phone" @click="selectDevice(false)">
          <Monitor :size="16" />网页端
        </button>
        <button :aria-pressed="phone" @click="selectDevice(true)">
          <Smartphone :size="16" />移动端
        </button>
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
      <svg
        class="wave"
        aria-hidden="true"
        viewBox="0 0 1440 640"
        preserveAspectRatio="none"
        fill="none"
      >
        <defs>
          <linearGradient id="spectrum">
            <stop stop-color="#5591ff" />
            <stop offset=".15" stop-color="#83e4ff" />
            <stop offset=".5" stop-color="#446aff" />
            <stop offset=".87" stop-color="#afa0ff" />
            <stop offset="1" stop-color="#985dff" />
          </linearGradient>
        </defs>
        <g stroke="url(#spectrum)" stroke-width="0.85">
          <path
            v-for="i in 52"
            :key="i"
            :opacity="0.53 - i * 0.009"
            :d="`M-10 ${80 + i * 5} C270 ${150 + i * 9} 285 ${590 - i * 5} 720 ${350 - i * 2} S1190 ${50 + i * 10} 1450 ${190 - i * 3}`"
          />
        </g>
      </svg>

      <div class="screen" :class="{ phone }">
        <div class="display">
          <div v-if="phone" class="status" aria-hidden="true">
            9:41
            <span class="flex items-center gap-1">
              <Signal :size="17" /><Wifi :size="17" /><BatteryFull :size="22" />
            </span>
          </div>
          <DemoWorkspace :key="revision" :mobile="phone || compact" />
        </div>
      </div>
    </div>
    <p class="relative mt-6 px-5 text-center text-sm leading-relaxed text-balance text-zinc-400">
      从回答开分支，点输入框里的 Harness 切换模型。<br
        class="sm:hidden"
      />预览使用预设问答，不会调用真实服务。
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
  color: #aeafb9;
  font-weight: 500;
  cursor: pointer;
}
.toolbar button:is(:hover, [aria-pressed='true']) {
  color: white;
}
.devices {
  border-radius: 999px;
  padding: 4px;
  background: #19191c;
  border: 1px solid #ffffff14;
}
.devices button {
  min-height: 34px;
  padding-inline: 0.875rem;
  font-size: 0.875rem;
  border-radius: inherit;
}
.devices button[aria-pressed='true'] {
  background: #39393e;
}
.stage {
  position: relative;
  isolation: isolate;
}
.stage::before,
.wave {
  position: absolute;
  z-index: -1;
  inset: -4% 0;
  width: 100%;
  height: 108%;
  pointer-events: none;
}
.stage::before {
  content: '';
  mask-image: linear-gradient(transparent, black 25%, black 80%, transparent);
  background:
    radial-gradient(ellipse 39% 49% at 17% 37%, #446bff80, transparent),
    radial-gradient(ellipse 40% 43% at 88% 35%, #7739e8a8, transparent),
    radial-gradient(ellipse 68% 50% at 50% 30%, #2740ad88, transparent);
}
.screen,
.display {
  display: flex;
  flex-direction: column;
}
.screen {
  width: var(--width);
  height: 560px;
  margin: auto;
  background: var(--bg-canvas);
  border-radius: 18px;
  border: 1px solid #ffffff38;
  box-shadow:
    0 24px 65px #0009,
    0 0 0 5px #ffffff08;
  overflow: hidden;
}
.display {
  min-height: 0;
  flex: 1;
}
/* iPhone 16 Pro body proportions, with a 402-point portrait workspace. */
.phone {
  width: min(314px, 89%);
  height: auto;
  aspect-ratio: 71.5 / 149.6;
  border: 7px solid #080809;
  border-radius: 48px;
  box-shadow:
    0 0 0 1px #aaa9a6,
    0 0 0 3px #514f50,
    0 20px 55px #000b;
}
.phone .display {
  zoom: 0.75;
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
