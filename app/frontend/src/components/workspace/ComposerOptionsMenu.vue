<script setup lang="ts">
import ComposerOptionsPanel from './ComposerOptionsPanel.vue';
import type { OptionPanelProps, OptionPanelEvents } from './ComposerOptionsPanel.vue';
import { computed, ref } from 'vue';
import { Box } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';

import HarnessIcon from '@/components/modals/HarnessIcon.vue';

const props = withDefaults(defineProps<OptionPanelProps>(), { mobile: true });
const emit = defineEmits<OptionPanelEvents>();

const harness = computed(() =>
  props.initialized ? props.harnessLabel(props.harnessId) : 'Harness',
);

const open = ref(false);
const pressed = ref(false);
const panel = ref<InstanceType<typeof ComposerOptionsPanel>>();
type Picker = Parameters<InstanceType<typeof ComposerOptionsPanel>['openPicker']>[0];
let initialFocus: Picker | null = null;

function openPicker(field: Picker) {
  if (props.disabled) return;
  if (open.value) return panel.value?.openPicker(field);
  initialFocus = field;
  open.value = true;
}

function focusOnOpen(event: Event) {
  if (!initialFocus) return;
  event.preventDefault();
  panel.value?.openPicker(initialFocus);
  initialFocus = null;
}

defineExpose({ openPicker, escape: (event: Event) => panel.value?.escape(event) });
</script>
<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <button
        type="button"
        data-testid="composer-harness"
        :class="{ pressed }"
        @pointerdown="pressed = !disabled && $event.button === 0"
        @pointerup="pressed = false"
        @pointercancel="pressed = false"
        @pointerleave="pressed = false"
        :disabled="disabled"
        :aria-busy="!initialized"
        :aria-label="initialized ? `提问选项，当前 Harness：${harness}` : '提问选项'"
        class="harness-trigger flex h-8 min-w-0 max-w-[min(9rem,40cqi)] cursor-pointer items-center gap-1.5 rounded-full border border-transparent min-[960px]:bg-[var(--bg-subtle)] px-3 text-sm text-[var(--text-muted)] transition-colors min-[960px]:hover:bg-[var(--border-default)] min-[960px]:hover:text-[var(--text-primary)] min-[960px]:focus-visible:border-[var(--accent-primary)] disabled:cursor-default min-[960px]:aria-expanded:bg-[var(--border-default)]"
      >
        <HarnessIcon
          v-if="initialized && harnessId"
          :harness="harnessIconKey(harnessId)"
          :size="16"
        />
        <Box v-else :size="16" aria-hidden="true" class="shrink-0 min-[960px]:hidden" />
        <span class="truncate max-[960px]:hidden">{{ harness }}</span>
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="top"
        align="end"
        :side-offset="8"
        :collision-padding="12"
        hide-when-detached
        aria-label="提问选项"
        data-testid="composer-options"
        class="z-50 flex items-end max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 text-sm text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
        @open-auto-focus="focusOnOpen"
        @escape-key-down="panel?.escape($event)"
      >
        <ComposerOptionsPanel
          ref="panel"
          v-bind="$props"
          @update:harness-id="emit('update:harnessId', $event)"
          @update:model="emit('update:model', $event)"
          @update:effort="emit('update:effort', $event)"
          @update:verbosity="emit('update:verbosity', $event)"
        />
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
@media (width < 960px) {
  .harness-trigger.pressed:enabled {
    color: var(--text-primary);
  }

  .harness-trigger[aria-expanded='true'] {
    color: var(--accent-primary);
  }

  @media (prefers-reduced-motion: no-preference) {
    .harness-trigger > svg {
      transition: transform 150ms ease-out;
    }

    .harness-trigger.pressed:enabled > svg {
      transform: scale(0.85);
      transition-duration: 80ms;
    }
  }
}
</style>
