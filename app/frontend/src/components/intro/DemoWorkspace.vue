<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useIntroEnglish } from './language';
import type { DemoFrame, DemoState } from '@/demo/frame';

const props = defineProps<DemoState>();
const emit = defineEmits<{ ready: [] }>();
const english = useIntroEnglish();
const frame = ref<DemoFrame>();
const ready = ref(false);
let observer: IntersectionObserver | undefined;

function render() {
  // Only plain scenario data crosses the boundary. Never pass a reactive store.
  frame.value?.renderDemo?.(JSON.parse(JSON.stringify({ ...props, english: english.value })));
}
watch([props, english], render, { deep: true });

function start() {
  render();
  requestAnimationFrame(() => {
    if (!frame.value) return;
    ready.value = true;
    emit('ready');
  });
}
async function load() {
  observer?.disconnect();
  const target = frame.value;
  if (!target) return;
  if (target.contentDocument?.URL !== 'about:srcdoc' || !target.contentDocument.body) {
    await new Promise((resolve) => target.addEventListener('load', resolve, { once: true }));
  }
  const { frameUrl } = await import('@/demo/frame');
  const doc = frame.value?.contentDocument;
  if (!doc) return;
  const policy = doc.createElement('meta');
  policy.httpEquiv = 'Content-Security-Policy';
  policy.content = "connect-src 'none'; form-action 'none'; frame-src 'none'";
  doc.head.append(policy);
  // Shared extracted styles may already belong to the host entry in production.
  for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
    doc.head.append(link.cloneNode(true));
  }

  const script = doc.createElement('script');
  script.type = 'module';
  script.src = frameUrl;
  doc.head.append(script);
}
onMounted(() => {
  if (!frame.value?.isConnected) return;
  if (typeof IntersectionObserver === 'undefined') return void load();
  observer = new IntersectionObserver(
    (entries) => {
      if (entries.some((entry) => entry.isIntersecting)) void load();
    },
    { rootMargin: '420px' },
  );
  observer.observe(frame.value);
});
onBeforeUnmount(() => {
  observer?.disconnect();
  frame.value?.disposeDemo?.();
});
</script>

<template>
  <iframe
    ref="frame"
    srcdoc="<!doctype html><html class='dark' style='color-scheme:dark;background:var(--bg-canvas,#212121)'><head></head><body inert></body></html>"
    data-curio-preview
    inert
    tabindex="-1"
    aria-hidden="true"
    class="workspace"
    :class="{ loading: !ready }"
    @demo-ready="start"
  />
</template>

<style scoped>
.workspace {
  display: block;
  flex: 1;
  width: 100%;
  min-width: 0;
  min-height: 0;
  border: none;
  pointer-events: none;
}
/* Keep the dark device backdrop visible through the initial blank document. */
.loading {
  opacity: 0;
}
</style>
