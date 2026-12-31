<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import ComposerOptionsPanel from '../workspace/ComposerOptionsPanel.vue';
import { demoHarness, harnesses } from './harnesses';

const props = defineProps<{ playing: boolean }>();
const harnessIds = harnesses.map((item) => item.icon_key);
const label = (id: string) => harnesses.find((item) => item.icon_key === id)?.display_name ?? id;
const harness = ref(demoHarness('codex'));
const selected = ref(0);
const model = computed(() => harness.value.models[selected.value]);
defineExpose({ model });

const panel = ref<InstanceType<typeof ComposerOptionsPanel>>();
const tap = ref<'model' | 'harness' | 'choice'>();
let timer: ReturnType<typeof setTimeout>;

// Drive the inert panel with local examples. Never focus or click real controls.
function* play() {
  yield 700;
  for (const field of ['model', 'harness'] as const) {
    tap.value = field;
    yield 220;
    tap.value = undefined;
    panel.value?.previewPage(field);
    yield field === 'model' ? 1500 : 1850;
    tap.value = 'choice';
    yield 220;
    tap.value = undefined;
    if (field === 'model') selected.value = 1;
    else harness.value = demoHarness('opencode');
    panel.value?.previewPage(null);
    yield 1200;
  }
}

const steps = play();
function advance() {
  clearTimeout(timer);
  if (document.hidden) return;
  const step = steps.next();
  if (!step.done) timer = setTimeout(advance, step.value);
}
onMounted(() => {
  if (!props.playing) return;
  document.addEventListener('visibilitychange', advance);
  advance();
});
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', advance);
  clearTimeout(timer);
});
</script>

<template>
  <div class="mobile-options" :data-tap="tap" inert>
    <ComposerOptionsPanel
      ref="panel"
      mobile
      initialized
      can-change-harness
      :harness-ids="harnessIds"
      :harness-id="harness.icon_key"
      :harness-label="label"
      :harness-icon-key="(id) => id"
      :model="model.id"
      :models="harness.models"
      effort="high"
      :disabled="false"
      :saving="false"
    />
  </div>
</template>

<style scoped>
.mobile-options {
  display: flex;
  align-items: end;
  min-height: 17.5rem;
  max-width: 17rem;
  margin-left: auto;
  font-size: 1rem;
}
@media (prefers-reduced-motion: no-preference) {
  [data-tap='model'] :deep([data-field='model']),
  [data-tap='harness'] :deep([data-field='harness']),
  [data-tap='choice'] :deep(.choice-group button:nth-child(2)) {
    background:
      radial-gradient(circle at center, var(--border-strong) 0.65rem, transparent 0.75rem),
      var(--bg-subtle);
  }
}
</style>
