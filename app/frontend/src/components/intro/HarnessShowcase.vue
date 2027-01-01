<script setup lang="ts">
import { computed, ref, watch, type Component } from 'vue';
import { Mic, Plus } from 'lucide-vue-next';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { effortLabel } from '@/lib/effortOrder';
import { useDisplayText } from '@/lib/displayText';
import DemoPointer from './DemoPointer.vue';
import { demoHarness } from './harnesses';
import { playSteps, useTourPointer } from './tour';

const props = defineProps<{ playing: boolean; modelDemo: Component; phone: boolean }>();
const tr = useDisplayText();
const stage = ref<HTMLElement>();
const harness = ref(demoHarness('codex'));
const model = computed(() => harness.value.models[0]);
const page = ref<'model' | 'harness' | null>(null);
const { pointer, move, click } = useTourPointer(stage, (root, target) =>
  root.querySelector(`[data-tour="${target}"], [data-testid="${target}"]`),
);

function* play(phone: boolean) {
  yield 650;
  yield* click('model-picker-trigger', phone);
  page.value = 'model';
  yield phone ? 2200 : 880; // Desktop: 880 ms pause + 440 ms travel = 1320 ms.

  if (phone) {
    yield* click('model-option-' + model.value.id, true);
    page.value = null;
    yield 550;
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
  [() => props.playing, () => props.phone],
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
    <component
      :is="modelDemo"
      :harness="harness"
      :page="playing ? page : phone ? null : 'harness'"
    />
    <DemoPointer :pointer="pointer" aria-hidden="true" />

    <div class="composer mt-3 flex items-center gap-3 rounded-full px-4 py-2.5" aria-hidden="true">
      <Plus :size="19" />
      <span class="min-w-0 flex-1 truncate text-[var(--text-muted)]">{{
        tr('输入你的问题…')
      }}</span>
      <span class="flex h-8 items-center gap-1.5 rounded-full bg-[var(--border-default)] px-3">
        <ModelIcon :model="model" />
        {{ effortLabel('high') }}
      </span>
      <Mic :size="18" />
    </div>
  </figure>
</template>

<style scoped>
.stage {
  position: relative;
  container-type: inline-size;
  background: var(--brand-haze), var(--brand-panel);
  padding: clamp(1rem, 5vw, 2.5rem) clamp(0.5rem, 3vw, 1.5rem);
}
.composer {
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  box-shadow: var(--shadow-popover);
}
@container (width < 30rem) {
  .composer {
    gap: 0.375rem;
    padding-inline: 0.625rem;
    font-size: 0.75rem;
  }
}
</style>
