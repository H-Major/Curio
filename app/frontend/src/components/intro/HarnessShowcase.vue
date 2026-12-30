<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';

import { Box, Check, ChevronRight, Cpu, Mic, MousePointer2, Plus, Text } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ComposerEffort from '@/components/workspace/ComposerEffort.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
import { demoHarness, harnesses } from './harnesses';

const tr = useDisplayText();
const english = useIntroEnglish();

const current = demoHarness('codex');
const model = current.models[0];
</script>

<template>
  <figure
    data-scene
    class="stage mt-7 rounded-2xl border border-[var(--brand-preview-border)] text-sm leading-normal text-[var(--text-primary)]"
    role="img"
    :aria-label="english ? `Hover to switch between ${harnesses.map(item => item.display_name).join(', ')} or choose a model, reasoning effort and response length.` : `提问选项示意。悬停在 Harness 上可切换 ${harnesses.map((item) => item.display_name).join('、')}，也可选择模型、思考强度和回答篇幅。`"
  >
    <div class="menus" inert>
      <div class="card">
        <div class="row relative rounded-[10px] bg-[var(--bg-subtle)]">
          <HarnessIcon :harness="current.icon_key" :size="17" />
          {{ current.display_name }}
          <MousePointer2
            class="pointer absolute top-1/2 left-[65%] z-10 fill-white stroke-black drop-shadow-md"
            :size="23"
            :stroke-width="1.5"
          />
          <ChevronRight class="ml-auto" :size="15" />
        </div>
        <div class="row">
          <Cpu :size="17" />
          {{ model.label }}
          <ChevronRight class="ml-auto" :size="15" />
        </div>
        <div class="controls">
          <ComposerEffort :model="model" effort="high" :disabled="false" :saving="false" />
          <div class="flex h-10.5 items-center gap-2.5">
            <Text :size="17" />
            <div
              class="segments grid flex-1 grid-cols-4 rounded-full p-0.5 text-center text-[13px]"
            >
              <span
                v-for="option in RESPONSE_VERBOSITY_OPTIONS"
                :key="option.value"
                class="rounded-full leading-8"
                :class="
                  option.value === 'default' && 'bg-[var(--bg-surface)] font-medium shadow-sm'
                "
              >
                {{ tr(option.label) }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="row font-medium"><Box :size="17" />Harness</div>
        <ul>
          <li v-for="item in harnesses" :key="item.icon_key" class="row">
            <HarnessIcon :harness="item.icon_key" :size="17" />
            {{ item.display_name }}
            <Check v-if="item.icon_key === current.icon_key" class="ml-auto" :size="17" />
          </li>
        </ul>
      </div>
    </div>

    <div class="composer mt-3 flex items-center gap-3 rounded-full px-4 py-2.5" aria-hidden="true">
      <Plus :size="19" />
      <span class="min-w-0 flex-1 truncate text-[var(--text-muted)]">{{ tr('输入你的问题…') }}</span>
      <span class="flex h-8 items-center gap-1.5 rounded-full bg-[var(--border-default)] px-3">
        <HarnessIcon :harness="current.icon_key" :size="16" />
        {{ current.display_name }}
      </span>
      <Mic :size="18" />
    </div>
  </figure>
</template>

<style scoped>
.stage {
  background: var(--brand-haze), var(--brand-panel);
  padding: clamp(1rem, 5vw, 2.5rem) clamp(0.5rem, 3vw, 1.5rem);
}
.menus {
  display: grid;
  grid-template-columns: 1fr 1fr;
  align-items: end;
  gap: 0.5rem;
  max-width: 32.5rem;
  margin-left: auto;
}
@media (min-width: 600px) {
  .composer {
    /* Keep the open menu aligned with the right edge of the Harness button. */
    width: calc(100% - 16.5rem + 3rem);
  }
}
.card,
.composer {
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  box-shadow: var(--shadow-popover);
}
.card {
  border-radius: 1rem;
  padding: 0.375rem;
}
.row {
  display: flex;
  align-items: center;
  gap: 0.625rem;
  min-height: 2.625rem;
  padding-inline: 0.625rem;
}
.row svg {
  flex-shrink: 0;
}
.controls,
ul {
  border-top: 1px solid var(--border-default);
  margin-top: 0.25rem;
  padding-top: 0.25rem;
}
.controls {
  padding-inline: 0.625rem;
  padding-bottom: 0.25rem;
}
.segments {
  background: color-mix(in srgb, var(--text-primary) 7%, var(--bg-surface));
}
@media (prefers-reduced-motion: no-preference) {
  [data-playing] .pointer {
    animation: point 1.25s var(--ease-standard) backwards;
  }
  [data-playing] .card + .card {
    transform-origin: left bottom;
    animation: menu 0.48s 0.64s var(--ease-standard) backwards;
  }
}
@keyframes point {
  from {
    transform: translate(18px, 220px);
  }
  35% {
    transform: translate(-12px, 90px);
  }
  64% {
    transform: translate(0, 0) scale(0.85);
  }
}
@keyframes menu {
  from {
    opacity: 0.4;
    transform: scale(0.96) translateX(-10px);
  }
}
@media (max-width: 540px) {
  .card {
    padding: 0.25rem;
    font-size: 0.75rem;
  }
  .row,
  .controls {
    padding-inline: 0.25rem;
  }
  .row,
  .controls > div,
  .composer {
    gap: 0.375rem;
  }
  .composer {
    padding-inline: 0.625rem;
    font-size: 0.75rem;
  }
  .segments {
    font-size: 0.6875rem;
  }
}
</style>
