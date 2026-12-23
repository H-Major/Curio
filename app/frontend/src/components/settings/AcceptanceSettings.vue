<script setup lang="ts">
import { computed, ref } from 'vue';
import { useAcceptanceQueue } from '@/composables/useAcceptanceQueue';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import BackgroundModelControls from '@/components/modals/BackgroundModelControls.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import AcceptancePanel from './AcceptancePanel.vue';
import AcceptanceProgram from './AcceptanceProgram.vue';
import AcceptanceQueue from './AcceptanceQueue.vue';

const props = defineProps<{ tabs: { harnessId: string; icon: string; label: string }[] }>();
const choice = defineModel<string>();
const batch = ref(false);
const selected = computed(() =>
  batch.value
    ? 'all'
    : (props.tabs.find((tab) => tab.harnessId === choice.value)?.harnessId ??
      props.tabs[0].harnessId),
);
function select(target: string) {
  batch.value = target === 'all';
  if (!batch.value) choice.value = target;
}
const settings = useSettingsStore();
const harnesses = computed(() => props.tabs.map((tab) => tab.harnessId));
const queue = useAcceptanceQueue(() => harnesses.value);
function openBatch() {
  if (selected.value === 'all') return;
  void queue.openBatch();
  select('all');
}
function changed() {
  void settings.refreshCapabilities().catch(() => {});
}
</script>

<template>
  <section class="space-y-3 text-sm">
    <div role="group" aria-label="选择验收程序" class="flex flex-wrap items-center gap-2">
      <Button
        v-for="tab in tabs"
        :key="tab.harnessId"
        size="sm"
        :aria-pressed="tab.harnessId === selected"
        :variant="tab.harnessId === selected ? 'default' : 'outline'"
        @click="select(tab.harnessId)"
      >
        <HarnessIcon :harness="tab.icon" :size="16" />{{ tab.label }}
      </Button>
      <Button
        size="sm"
        :aria-pressed="selected === 'all'"
        :variant="selected === 'all' ? 'default' : 'outline'"
        @click="openBatch"
        >一键验收全部</Button
      >
    </div>
    <AcceptanceQueue :queue="queue" :selected="selected" @open="select" />
    <AcceptancePanel
      v-if="selected === 'all'"
      :queue="queue"
      :harnesses="harnesses"
      @open="select"
      @changed="changed"
    />
    <AcceptanceProgram
      v-else
      :key="selected"
      :harness-id="selected"
      :queue="queue"
      @changed="changed"
    />
    <details class="rounded-xl border border-[var(--border-default)] p-3 text-sm">
      <summary class="cursor-pointer">
        辅助配置模型 · {{ settings.globalSettings.configuration_model ? '已设置' : '可选' }}
      </summary>
      <BackgroundModelControls class="mt-3" purpose="configuration">
        所有 Harness
        共用。点击“判断版本区间”时，用你的连接判断版本先后，支持联网的模型可以查询官方发布记录。每次判断可能消耗模型额度。
      </BackgroundModelControls>
    </details>
  </section>
</template>
