<script setup lang="ts">
import { computed, ref } from 'vue';
import { harnessIconKey, harnessLabel } from '@/lib/harnessLabel';
import { useSettingsStore } from '@/stores/settings';
import type { ResponseVerbosity } from '@/types/api';
import ComposerOptionsPanel from './ComposerOptionsPanel.vue';
import ComposerOptionsMenu from './ComposerOptionsMenu.vue';

const props = defineProps<{
  previousHarness?: string;
  inline?: boolean;
  mobile?: boolean;
  harnessId: string;
  canChangeHarness: boolean;
  model: string | null;
  effort: string | null;
  verbosity: ResponseVerbosity;
  disabled: boolean;
  saving: boolean;
}>();
const emit = defineEmits<{
  'update:harnessId': [id: string];
  'update:model': [id: string];
  'update:effort': [value: string | null];
  'update:verbosity': [value: ResponseVerbosity];
}>();

const settings = useSettingsStore();
const panelProps = computed(() => {
  const { previousHarness, ...fields } = props;
  const ids = settings.availableHarnessIds;
  return {
    ...fields,
    harnessIds: previousHarness && !ids.includes(previousHarness) ? [...ids, previousHarness] : ids,
  };
});
const menu = ref<InstanceType<typeof ComposerOptionsMenu | typeof ComposerOptionsPanel>>();
defineExpose({
  escape(event: Event) {
    menu.value?.escape(event);
  },
  openPicker(field: Parameters<InstanceType<typeof ComposerOptionsMenu>['openPicker']>[0]) {
    menu.value?.openPicker(field);
  },
});
</script>

<template>
  <component
    :is="inline ? ComposerOptionsPanel : ComposerOptionsMenu"
    ref="menu"
    v-bind="panelProps"
    :initialized="settings.isInitialized"
    :harness-label="harnessLabel"
    :harness-icon-key="harnessIconKey"
    :models="settings.modelsFor(harnessId)"
    :paged="!!settings.harness(harnessId)?.catalog"
    @update:harness-id="emit('update:harnessId', $event)"
    @update:model="emit('update:model', $event)"
    @update:effort="emit('update:effort', $event)"
    @update:verbosity="emit('update:verbosity', $event)"
  />
</template>
