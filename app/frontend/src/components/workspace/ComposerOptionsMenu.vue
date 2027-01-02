<script setup lang="ts">
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { useDisplayText } from '@/lib/displayText';
import ComposerOptionsPanel from './ComposerOptionsPanel.vue';
import type { OptionPanelProps, OptionPanelEvents } from './ComposerOptionsPanel.vue';
import { computed, ref, watch } from 'vue';
import { modelName } from '@/composables/useModelChoices';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import { effortLabel } from '@/lib/effortOrder';

const tr = useDisplayText();

const props = withDefaults(
  defineProps<OptionPanelProps & { verifying?: boolean; mobileAnchor?: HTMLElement }>(),
  { mobile: true, mobileAnchor: undefined },
);
const emit = defineEmits<OptionPanelEvents>();

const current = computed(() => props.models.find((model) => model.id === props.model));
const effort = computed(() => {
  const model = current.value;
  if (!model) return tr(props.model ? '请重选模型' : '请选择模型');
  if (props.needsEffort) return tr('选强度');
  if (!model.supports_effort) return effortLabel();
  const level = model.efforts.find((e) => e.value === (props.effort ?? model.default_effort));
  return !level && props.effort ? tr('请重选') : effortLabel(level);
});
const description = computed(() =>
  [tr('提问选项'), current.value && modelName(current.value), effort.value].filter(Boolean).join(' · '),
);

const open = ref(false);
const trigger = ref<HTMLButtonElement>();
const content = ref<InstanceType<typeof PopoverContent>>();

// Reka 会等触摸合成 click 才关闭，输入框可能已唤起键盘。
watch(() => open.value && props.mobile, (active, _, onCleanup) => {
  if (!active) return;
  function dismissOutside(event: PointerEvent) {
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (trigger.value?.contains(target) || content.value?.$el.contains(target)) return;
    open.value = false;
  }
  document.addEventListener('pointerdown', dismissOutside, true);
  onCleanup(() => document.removeEventListener('pointerdown', dismissOutside, true));
});

// Keep the trigger interactive while the foreground session check blocks edits.
const panelProps = computed(() => {
  const { verifying, mobileAnchor: _mobileAnchor, ...fields } = props;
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
        ref="trigger"
        type="button"
        data-testid="composer-harness"
        :disabled="disabled"
        :aria-busy="!initialized"
        :aria-label="description"
        :title="description"
        :class="{ mobile }"
        class="harness-trigger flex h-8 min-w-0 max-w-[min(9rem,40cqi)] cursor-pointer items-center gap-1.5 rounded-full border border-transparent desktop:bg-[var(--bg-subtle)] px-3 text-sm text-[var(--text-muted)] transition-colors desktop:hover:bg-[var(--border-default)] desktop:hover:text-[var(--text-primary)] desktop:focus-visible:border-[var(--control-outline)] disabled:cursor-default desktop:aria-expanded:bg-[var(--border-default)]"
      >
        <ModelIcon :model="current ?? model" :size="mobile ? 20 : 16" />
        <span class="truncate">{{ effort }}</span>
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        ref="content"
        side="top"
        :reference="mobileAnchor"
        :align="mobileAnchor ? 'center' : 'end'"
        :side-offset="mobileAnchor ? 0 : 8"
        :data-composer-aligned="mobileAnchor ? '' : undefined"
        :collision-padding="12"
        hide-when-detached
        :aria-label="tr('提问选项')"
        data-testid="composer-options"
        class="composer-options-popover composer-question-popover group/popover relative z-50 w-64 text-[var(--text-primary)]"
        @open-auto-focus="focusOnOpen"
        @escape-key-down="panel?.escape($event)"
      >
        <ComposerOptionsPanel
          ref="panel"
          v-bind="panelProps"
          @update:harness-id="emit('update:harnessId', $event)"
          @update:model="emit('update:model', $event)"
          @update:effort="emit('update:effort', $event)"
        />
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
:global(.composer-question-popover) {
  --composer-menu-max-width: 320px;
}

.harness-trigger.mobile {
  font-size: calc(var(--text-sm) + 0.0625rem);

  &:not(:where([data-composer-preview] *)) {
    height: 36px;
    max-width: min(7rem, 30cqi);
    padding-inline: 4px;
    gap: 4px;
  }

  &[data-icon-pressed]:enabled {
    color: var(--text-primary);
  }

  &[aria-expanded='true'] {
    color: var(--text-primary);
  }
}
</style>
