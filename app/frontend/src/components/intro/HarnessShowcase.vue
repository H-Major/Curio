<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import DemoWorkspace from './DemoWorkspace.vue';
import { initialScene } from './previewTour';
import { useDisplayText } from '@/lib/displayText';
import DemoPointer from './DemoPointer.vue';
import { demoHarness } from './harnesses';
import { playSteps, useTourPointer } from './tour';

const props = defineProps<{ playing: boolean; phone: boolean }>();
const tr = useDisplayText();
const stage = ref<HTMLElement>();
const harness = ref(demoHarness('codex'));
const model = computed(() => harness.value.models[0]);
const page = ref<'model' | 'harness' | null>(null);
const ready = ref(false);
const scene = initialScene();
const { pointer, move, click } = useTourPointer(stage);

function* play(phone: boolean) {
  yield 650;
  yield* click('model-picker-trigger', phone);
  page.value = 'model';
  yield phone ? 2200 : 880; // Desktop: 880 ms pause + 440 ms travel = 1320 ms.

  yield* click('model-option-' + model.value.id, phone);
  page.value = null;
  yield 550;
  if (phone) {
    yield* click('harness-picker-trigger', true);
  } else {
    move('harness-picker-trigger');
    yield pointer.travelMs;
  }
  page.value = 'harness';
  yield 1150;
  yield* click('harness-option-opencode', phone);
  harness.value = demoHarness('opencode');
  page.value = null;
  yield 1050;

  yield* click('model-picker-trigger', phone);
  page.value = 'model';
}

watch(
  [() => props.playing && ready.value, () => props.phone],
  ([playing, phone], _, cleanup) => {
    harness.value = demoHarness('codex');
    page.value = null;
    pointer.target = '';
    pointer.pressing = false;
    if (playing) cleanup(playSteps(play(phone)));
  },
  { immediate: true },
);
</script>

<template>
  <figure
    ref="stage"
    data-scene="harnesses"
    class="stage mt-7 rounded-2xl border border-[var(--brand-preview-border)] text-sm leading-normal text-[var(--text-primary)]"
    role="img"
    :aria-label="tr('展开 Codex 模型列表，切换到 OpenCode，再展开 OpenCode 模型列表。')"
  >
    <div class="model-screen" :class="phone ? 'handset' : 'computer'">
      <DemoWorkspace
        :scene="scene"
        :mobile="phone"
        :model="{ id: harness.icon_key, page: playing ? page : phone ? null : 'harness' }"
        @ready="ready = true"
      />
    </div>
    <DemoPointer :pointer="pointer" aria-hidden="true" />
  </figure>
</template>
<style scoped>
.stage {
  position: relative;
  overflow: hidden;
  max-width: 640px;
  background: var(--bg-canvas);
}
.model-screen {
  display: flex;
  height: 375px;
}
</style>
