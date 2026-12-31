<script setup lang="ts">
import { computed } from 'vue';
import { Box, Check, ChevronsUpDown } from 'lucide-vue-next';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ComposerEffort from '@/components/workspace/ComposerEffort.vue';
import { demoHarness, harnesses } from './harnesses';

const props = defineProps<{
  harness: ReturnType<typeof demoHarness>;
  page: 'model' | 'harness' | null;
}>();
const model = computed(() => props.harness.models[0]);
</script>

<template>
  <div class="menus" inert>
    <div class="card">
      <ComposerEffort :model="model" effort="high" :disabled="false" :saving="false">
        <template #harness>
          <div
            data-tour="harness-picker-trigger"
            class="trigger relative row-span-2 grid place-items-center rounded-[10px] bg-[var(--bg-subtle)]"
          >
            <HarnessIcon :harness="harness.icon_key" :size="32" />
          </div>
        </template>
        <template #model>
          <div
            data-tour="model-picker-trigger"
            class="model relative truncate px-5.5 text-center leading-7 text-[var(--text-secondary)]"
          >
            {{ model.label }}
            <ChevronsUpDown class="absolute top-1/2 right-1 -translate-y-1/2" :size="15" />
          </div>
        </template>
      </ComposerEffort>
    </div>

    <div v-if="page" :key="page" class="card list">
      <template v-if="page === 'model'">
        <div class="row font-medium">
          <HarnessIcon :harness="harness.icon_key" :size="17" />{{ harness.display_name }}
        </div>
        <ul>
          <li v-for="item in harness.models" :key="item.id" class="row">
            <ModelIcon :model="item" :size="17" />{{ item.label }}
            <Check v-if="item.id === model.id" class="ml-auto" :size="17" />
          </li>
        </ul>
      </template>
      <template v-else>
        <div class="row font-medium"><Box :size="17" />Harness</div>
        <ul>
          <li v-for="item in harnesses" :key="item.icon_key" :data-tour="'harness-option-' + item.icon_key" class="row">
            <HarnessIcon :harness="item.icon_key" :size="17" />
            {{ item.display_name }}
            <Check v-if="item.icon_key === harness.icon_key" class="ml-auto" :size="17" />
          </li>
        </ul>
      </template>
    </div>
  </div>
</template>

<style scoped>
.menus {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
  align-items: end;
  min-height: 17.25rem;
  max-width: 32.75rem;
  margin-left: auto;
}
.menus > .card:first-child {
  grid-area: 1 / 2;
}
.menus > .card + .card {
  grid-area: 1 / 1;
}
.card {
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
  [data-playing] .list {
    transform-origin: right bottom;
    animation: menu 240ms var(--ease-standard);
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
  .row {
    gap: 0.375rem;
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
