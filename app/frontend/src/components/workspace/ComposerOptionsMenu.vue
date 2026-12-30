<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import ComposerOptionsPanel from './ComposerOptionsPanel.vue';
import type { OptionPanelProps, OptionPanelEvents } from './ComposerOptionsPanel.vue';
import { computed, ref, watch } from 'vue';
import { Box } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';

import HarnessIcon from '@/components/modals/HarnessIcon.vue';

const tr = useDisplayText();

const props = withDefaults(defineProps<OptionPanelProps & { verifying?: boolean }>(), {
  mobile: true,
});
const emit = defineEmits<OptionPanelEvents>();

const harness = computed(() =>
  props.initialized ? props.harnessLabel(props.harnessId) : 'Harness',
);

const open = ref(false);
// Keep the trigger interactive while the foreground session check blocks edits.
const panelProps = computed(() => {
  const { verifying, ...fields } = props;
  return { ...fields, disabled: fields.disabled || !!verifying };
});
watch(() => props.verifying, (checking) => {
  if (checking && document.hidden) {
    open.value = false;
    initialFocus = null;
  }
});
const panel = ref<InstanceType<typeof ComposerOptionsPanel>>();
type Picker = Parameters<InstanceType<typeof ComposerOptionsPanel>['openPicker']>[0];
let initialFocus: Picker | null = null;

function openPicker(field: Picker) {
  if (panelProps.value.disabled) return;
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
        :disabled="disabled"
        :aria-busy="!initialized"
        :aria-label="initialized ? tr('提问选项，当前 Harness：') + harness : tr('提问选项')"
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
        :aria-label="tr('提问选项')"
        data-testid="composer-options"
        class="composer-options-popover group/popover relative z-50 w-64 max-w-[calc(100vw-1.5rem)] text-sm text-[var(--text-primary)]"
        @open-auto-focus="focusOnOpen"
        @escape-key-down="panel?.escape($event)"
      >
        <ComposerOptionsPanel
          ref="panel"
          v-bind="panelProps"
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
  .harness-trigger:not(:where([data-composer-preview] *)) {
    width: calc(var(--spacing) * 9);
    min-width: calc(var(--spacing) * 9);
    height: calc(var(--spacing) * 9);
    justify-content: center;
    padding-inline: 0;
  }

  .harness-trigger:not(:where([data-composer-preview] *)) > svg {
    width: calc(var(--spacing) * 5);
    height: calc(var(--spacing) * 5);
  }

  .harness-trigger[data-icon-pressed]:enabled {
    color: var(--text-primary);
  }

  .harness-trigger[aria-expanded='true'] {
    color: var(--accent-primary);
  }
}
</style>
