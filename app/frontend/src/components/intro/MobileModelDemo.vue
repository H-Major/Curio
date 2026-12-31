<script setup lang="ts">
import { ref, watch } from 'vue';
import ComposerOptionsPanel from '../workspace/ComposerOptionsPanel.vue';
import { demoHarness, harnesses } from './harnesses';

const props = defineProps<{
  harness: ReturnType<typeof demoHarness>;
  page: 'model' | 'harness' | null;
}>();
const harnessIds = harnesses.map((item) => item.icon_key);
const label = (id: string) => harnesses.find((item) => item.icon_key === id)?.display_name ?? id;
const panel = ref<InstanceType<typeof ComposerOptionsPanel>>();

watch(
  () => props.page,
  (page) => panel.value?.previewPage(page),
  { flush: 'post' },
);
</script>

<template>
  <div class="mobile-options" inert>
    <ComposerOptionsPanel
      ref="panel"
      mobile
      initialized
      can-change-harness
      :harness-ids="harnessIds"
      :harness-id="harness.icon_key"
      :harness-label="label"
      :harness-icon-key="(id) => id"
      :model="harness.models[0].id"
      :models="harness.models"
      effort="high"
      :disabled="false"
      :saving="false"
    />
  </div>
</template>

<style scoped>
.mobile-options {
  display: flex;
  align-items: end;
  min-height: 18rem;
  max-width: 17rem;
  margin-left: auto;
  font-size: 1rem;
}
</style>
