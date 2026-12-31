<script setup lang="ts">
import { ref, type Component } from 'vue';
import { Mic, Plus } from 'lucide-vue-next';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { effortLabel } from '@/lib/effortOrder';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';

import { demoHarness, harnesses } from './harnesses';

defineProps<{ playing: boolean; modelDemo: Component; phone: boolean }>();
const tr = useDisplayText();
const english = useIntroEnglish();

const model = demoHarness('codex').models[0];
const menu = ref<{ model?: typeof model }>();
</script>

<template>
  <figure
    data-scene="harnesses"
    class="stage mt-7 rounded-2xl border border-[var(--brand-preview-border)] text-sm leading-normal text-[var(--text-primary)]"
    role="img"
    :aria-label="
      phone
        ? tr('点按模型名或 Harness 图标展开列表，选择后返回提问选项。')
        : english
          ? `Hover to switch between ${harnesses.map((item) => item.display_name).join(', ')} or choose a model and reasoning effort.`
          : `提问选项示意。悬停在 Harness 上可切换 ${harnesses.map((item) => item.display_name).join('、')}，也可选择模型和思考强度。`
    "
  >
    <component
      :is="modelDemo"
      ref="menu"
      :key="phone ? String(playing) : 'desktop'"
      :playing="playing"
    />

    <div class="composer mt-3 flex items-center gap-3 rounded-full px-4 py-2.5" aria-hidden="true">
      <Plus :size="19" />
      <span class="min-w-0 flex-1 truncate text-[var(--text-muted)]">{{
        tr('输入你的问题…')
      }}</span>
      <span class="flex h-8 items-center gap-1.5 rounded-full bg-[var(--border-default)] px-3">
        <ModelIcon :model="menu?.model ?? model" />
        {{ effortLabel('high') }}
      </span>
      <Mic :size="18" />
    </div>
  </figure>
</template>

<style scoped>
.stage {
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
