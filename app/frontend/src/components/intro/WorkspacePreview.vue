<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';

import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Monitor, Pause, Play, RotateCcw, Smartphone } from 'lucide-vue-next';
import DemoWorkspace from './DemoWorkspace.vue';
import type { IntroFeature } from './FeatureShowcase.vue';

const tr = useDisplayText();
const english = useIntroEnglish();

const props = defineProps<{ sceneActive: boolean }>();
const emit = defineEmits<{ deviceChange: [scene: HTMLElement] }>();

const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)');
const reduced = ref(preference?.matches ?? false);
const automatic = ref(true);
const motion = computed(() => automatic.value && !reduced.value);
function syncPreference(event: MediaQueryListEvent) {
  reduced.value = event.matches;
  if (reduced.value) {
    hasManualSession = true;
    clearTarget();
  }
}
const phone = ref(false);
const frame = ref<HTMLElement>();
const screen = ref<HTMLElement>();
const desktopZoom = ref(1);
let observer: ResizeObserver | undefined;

// 设备选择决定布局。宿主页较窄时，按比例缩放完整的桌面预览。
onMounted(() => {
  preference?.addEventListener?.('change', syncPreference);
  if (!screen.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) => {
    desktopZoom.value = Math.min(1, entry.contentRect.width / 960);
  });
  observer.observe(screen.value);
});
onBeforeUnmount(() => {
  preference?.removeEventListener?.('change', syncPreference);
  observer?.disconnect();
});

const revision = ref(0);
const restart = ref(0);
const tour = ref<InstanceType<typeof DemoWorkspace>>();
const workspace = ref<InstanceType<typeof DemoWorkspace>>();
const showingTarget = ref(false);
const touring = computed(() => motion.value && props.sceneActive && !showingTarget.value);
watch(
  phone,
  () => {
    if (frame.value && !showingTarget.value) emit('deviceChange', frame.value);
  },
  { flush: 'post' },
);
watch(
  () => props.sceneActive,
  (active) => {
    if (!active) clearTarget();
  },
);
let hasManualSession = reduced.value;

async function toggleMotion() {
  // On first takeover open the scene on screen, then prefer the visitor's own progress.
  const target = !hasManualSession && tour.value?.tourTarget();
  automatic.value = !automatic.value;
  clearTarget();
  hasManualSession = true;
  if (!target) return;
  await nextTick();
  if (target === 'parent') workspace.value?.openParent();
  else if (target === 'delay') workspace.value?.openAccessExample(false);
  else workspace.value?.openFeature(target);
}
function clearTarget() {
  showingTarget.value = false;
}
function reset() {
  clearTarget();
  if (touring.value) restart.value++;
  else revision.value++;
}

// Keep a requested example on screen until the visitor moves away or resets it.
async function showTarget() {
  hasManualSession = true;
  showingTarget.value = true;
  await nextTick();
  return workspace.value;
}
function takeOver() {
  hasManualSession = true;
  automatic.value = false;
  clearTarget();
}
async function openAccessExample(mobile: boolean) {
  phone.value = mobile;
  (await showTarget())?.openAccessExample(mobile);
}
async function openFeature(feature: IntroFeature) {
  (await showTarget())?.openFeature(feature);
}
defineExpose({ openAccessExample, openFeature });
</script>

<template>
  <section id="preview" class="preview" :aria-label="tr('Curio 工作区交互预览')">
    <div ref="frame" class="frame" :class="{ handheld: phone }" data-scene="preview">
      <div class="toolbar">
        <span v-if="!phone" class="lights" aria-hidden="true" />
        <button
          class="motion"
          :title="motion ? tr('关闭动画') : tr('开启动画')"
          :aria-label="motion ? tr('关闭动画') : tr('开启动画')"
          @click="toggleMotion"
        >
          <Pause v-if="motion" :size="15" />
          <Play v-else :size="15" />
          <span>{{ motion ? tr('关闭动画') : tr('开启动画') }}</span>
        </button>
        <div class="devices" role="group" :aria-label="tr('预览设备')">
          <button :aria-pressed="!phone" @click="phone = false">
            <Monitor :size="16" />{{ tr('桌面端') }}
          </button>
          <button :aria-pressed="phone" @click="phone = true">
            <Smartphone :size="16" />{{ tr('移动端') }}
          </button>
        </div>
        <button class="reset" :title="tr('重置预览')" :aria-label="tr('重置预览')" @click="reset">
          <RotateCcw :size="16" />
          <span>{{ tr('重置预览') }}</span>
        </button>
      </div>

      <div ref="screen" class="screen" :class="{ phone }">
        <div
          class="display"
          :inert="touring || undefined"
          :style="{ zoom: phone ? 0.75 : desktopZoom }"
          @pointerdown.capture="takeOver"
          @focusin="takeOver"
        >
          <div v-if="phone" class="status" aria-hidden="true">
            <span>9:41</span>
            <span class="island" />
            <svg viewBox="0 0 78 16" fill="currentColor">
              <rect
                v-for="i in 4"
                :key="i"
                :x="(i - 1) * 5.5"
                :y="12 - i * 2.5"
                width="4"
                :height="2 + i * 2.5"
                rx="1.1"
              />
              <path
                d="M26 5a14 14 0 0 1 19 0l-2.1 2.2a11 11 0 0 0-14.8 0z
                M29.5 8.6a9 9 0 0 1 12 0l-2.1 2.2a6 6 0 0 0-7.8 0z
                M33 12.2a3.8 3.8 0 0 1 5 0l-2.5 2.7z"
              />
              <rect x="50.5" y="1.5" width="24.5" height="13" rx="4.3" />
              <path d="M76.4 5.5a2.8 2.8 0 0 1 0 5Z" opacity=".6" />
            </svg>
          </div>
          <DemoWorkspace
            v-if="touring"
            ref="tour"
            :key="`${phone}-${restart}-${english}`"
            :mobile="phone"
            autoplay
          />
          <KeepAlive :key="revision">
            <DemoWorkspace v-if="!touring" ref="workspace" :mobile="phone" />
          </KeepAlive>
        </div>
      </div>
    </div>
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
.display[inert] {
  pointer-events: none;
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
  display: grid;
  grid-template-columns: 1fr 24% 1fr;
  align-items: center;
  justify-items: center;
  height: 62px;
  flex-shrink: 0;
  color: white;
  font:
    600 17px/1 -apple-system,
    BlinkMacSystemFont,
    Arial,
    sans-serif;
  letter-spacing: -0.025em;
}
.status > span:first-child {
  margin-left: 8%;
}
.status svg {
  width: min(78px, 62%);
  margin-right: 6%;
}
.island {
  display: flex;
  align-items: center;
  justify-content: end;
  width: 100%;
  height: 36px;
  padding-right: 10px;
  border-radius: 999px;
  background: black;
}
.island::after {
  content: '';
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--brand-camera);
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
