<script setup lang="ts">
import { computed, ref, watch, onMounted } from 'vue';
import ComposerOptionsPanel from '@/components/workspace/ComposerOptionsPanel.vue';
import Composer from '@/components/workspace/Composer.vue';
import { useBranchStore } from '@/stores';
import { conversation } from './fixtures';
import { stories } from '@/components/intro/conversation';
import { initialScene } from '@/components/intro/previewTour';
import { useDisplayText } from '@/lib/displayText';
import { demoHarness, harnesses } from '@/components/intro/harnesses';

const props = defineProps<{
  id: string;
  mobile: boolean;
  page: 'model' | 'harness' | null;
}>();
const harness = computed(() => demoHarness(props.id));
const branches = useBranchStore();
const tr = useDisplayText();
watch(
  harness,
  (h) => {
    const branch = conversation(initialScene(), false, stories.preview, tr);
    branches.currentBranchId = branch.id;
    branches.branchesById[branch.id] = {
      ...branch,
      harness_id: h.icon_key,
      next_model: h.models[0].id,
      next_effort: 'high',
    };
  },
  { immediate: true },
);
const harnessIds = harnesses.map((item) => item.icon_key);
const label = (id: string) => harnesses.find((item) => item.icon_key === id)?.display_name ?? id;
const panel = ref<InstanceType<typeof ComposerOptionsPanel>>();

onMounted(() => panel.value?.previewPage(props.page));
watch(
  () => props.page,
  (page) => panel.value?.previewPage(page),
  { flush: 'post' },
);
</script>

<template>
  <div class="flex h-full flex-col justify-end gap-3">
    <div class="relative mr-6 ml-auto flex w-64 items-end text-sm">
      <ComposerOptionsPanel
        ref="panel"
        :mobile="mobile"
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
    <Composer branch-id="client" />
  </div>
</template>
