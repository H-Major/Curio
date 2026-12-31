<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { playSteps } from './tour';
import MobileModelDemo from './MobileModelDemo.vue';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { effortLabel } from '@/lib/effortOrder';
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';

import { Box, Check, ChevronsUpDown, Mic, MousePointer2, Plus } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ComposerEffort from '@/components/workspace/ComposerEffort.vue';
import { demoHarness, harnesses } from './harnesses';

const props = defineProps<{ playing: boolean }>();
const phoneQuery = window.matchMedia?.('(width < 640px)');
const phone = ref(phoneQuery?.matches ?? false);
function switchLayout(event: MediaQueryListEvent) {
  phone.value = event.matches;
}
phoneQuery?.addEventListener?.('change', switchLayout);
onBeforeUnmount(() => phoneQuery?.removeEventListener?.('change', switchLayout));

const tr = useDisplayText();
const english = useIntroEnglish();

const phoneDemo = ref<InstanceType<typeof MobileModelDemo>>();
const current = demoHarness('codex');
const model = current.models[0];
const showingModels = ref(false);

function* desktopTour() {
  yield 2850;
  showingModels.value = true;
  yield 3500;
  showingModels.value = false;
}

watch(
  [() => props.playing, phone],
  ([playing, narrow], _, cleanup) => {
    showingModels.value = false;
    if (playing && !narrow) cleanup(playSteps(desktopTour()));
  },
  { immediate: true },
);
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
    <MobileModelDemo v-if="phone" ref="phoneDemo" :key="String(playing)" :playing="playing" />
    <div v-else class="menus" :class="{ choosing: showingModels }" inert>
      <div class="card">
        <ComposerEffort :model="model" effort="high" :disabled="false" :saving="false">
          <template #harness>
            <div
              class="trigger relative row-span-2 grid place-items-center rounded-[10px] bg-[var(--bg-subtle)]"
            >
              <HarnessIcon :harness="current.icon_key" :size="32" />
              <MousePointer2
                class="pointer absolute top-1/2 left-[65%] z-10 fill-white stroke-black drop-shadow-md"
                :size="23"
                :stroke-width="1.5"
              />
            </div>
          </template>
          <template #model>
            <div
              class="model relative truncate px-5.5 text-center leading-7 text-[var(--text-secondary)]"
            >
              {{ model.label }}
              <ChevronsUpDown class="absolute top-1/2 right-1 -translate-y-1/2" :size="15" />
            </div>
          </template>
        </ComposerEffort>
      </div>

      <div class="card">
        <template v-if="showingModels">
          <div class="row font-medium">
            <HarnessIcon :harness="current.icon_key" :size="17" />Codex
          </div>
          <ul>
            <li v-for="item in current.models" :key="item.id" class="row">
              <ModelIcon :model="item" :size="17" />{{ item.label }}
              <Check v-if="item.id === model.id" class="ml-auto" :size="17" />
            </li>
          </ul>
        </template>
        <template v-else>
          <div class="row font-medium"><Box :size="17" />Harness</div>
          <ul>
            <li v-for="item in harnesses" :key="item.icon_key" class="row">
              <HarnessIcon :harness="item.icon_key" :size="17" />
              {{ item.display_name }}
              <Check v-if="item.icon_key === current.icon_key" class="ml-auto" :size="17" />
            </li>
          </ul>
        </template>
      </div>
    </div>

    <div class="composer mt-3 flex items-center gap-3 rounded-full px-4 py-2.5" aria-hidden="true">
      <Plus :size="19" />
      <span class="min-w-0 flex-1 truncate text-[var(--text-muted)]">{{
        tr('输入你的问题…')
      }}</span>
      <span class="flex h-8 items-center gap-1.5 rounded-full bg-[var(--border-default)] px-3">
        <ModelIcon :model="phoneDemo?.model ?? model" />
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
.menus {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
  align-items: end;
  max-width: 32.75rem;
  margin-left: auto;
}
.menus > .card:first-child {
  grid-area: 1 / 2;
}
.menus > .card + .card {
  grid-area: 1 / 1;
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
ul {
  border-top: 1px solid var(--border-default);
  margin-top: 0.25rem;
  padding-top: 0.25rem;
}
@media (prefers-reduced-motion: no-preference) {
  .pointer {
    transition: translate 320ms var(--ease-standard);
  }
  .choosing .pointer {
    translate: 6rem 0;
  }
  .card + .card ul {
    animation: menu 240ms var(--ease-standard);
  }
  [data-playing] .pointer {
    animation: point 1.25s var(--ease-standard) backwards;
  }
  [data-playing] .card + .card {
    transform-origin: right bottom;
    animation: menu 0.48s 0.64s var(--ease-standard) backwards;
  }
}
@keyframes point {
  from {
    transform: translate(min(132px, 24cqi), 132px);
  }
  35% {
    transform: translate(min(115px, 21cqi), 108px);
  }
  64% {
    transform: translate(0, 0) scale(0.85);
  }
}
@keyframes menu {
  from {
    opacity: 0;
    transform: scale(0.96) translateX(6px);
  }
}
@container (width < 30rem) {
  .menus {
    gap: 0.5rem;
  }
  .card {
    padding: 0.25rem;
    font-size: 0.75rem;
  }
  .row {
    padding-inline: 0.25rem;
  }
  .row,
  .composer {
    gap: 0.375rem;
  }
  .composer {
    padding-inline: 0.625rem;
    font-size: 0.75rem;
  }
}
@container (width < 26rem) {
  .menus {
    grid-template-columns: 1.1fr 1fr;
  }
  .card :deep(.summary) {
    grid-template-columns: 2.5rem minmax(0, 1fr);
    row-gap: 0.25rem;
  }
  .trigger {
    grid-row: 1;
    min-height: 2.5rem;
  }
  .model {
    grid-column: 1 / -1;
    padding-inline: 0 1rem;
  }
  .model svg {
    right: 0;
  }
  .row {
    min-height: 2.25rem;
    padding-block: 0.25rem;
    line-height: 1.25;
  }
}
</style>
