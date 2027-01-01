<script setup lang="ts">
import { computed, ref } from 'vue';
import { useTimelineStore } from '@/stores/timeline';
import { getApiClient } from '@/api/transport';
import { generateUuid } from '@/lib/utils';
import { blocks } from '@/engine/timeline';
import TimelineBlock from './TimelineBlock.vue';
const props = defineProps<{ branch: string }>();
const names = { title: '自动命名', summary: '分支摘要', compression: '上下文压缩', answer: '回答' };
const timelines = useTimelineStore();
const api = getApiClient();
const busy = ref<Record<string, boolean>>({});
const tasks = computed(() =>
  Object.values(timelines.views).filter(
    (v) =>
      v.head.branch_id === props.branch &&
      v.head.purpose !== 'answer' &&
      (v.head.phase !== 'ended' || v.head.background_count) &&
      v.items.length,
  ),
);
async function stop(id: string) {
  busy.value[id] = true;
  try {
    await api.execution!(id, 'cancel', { operation_id: generateUuid() });
  } catch {
    await timelines.sync(id);
  }
}
</script>
<template>
  <div
    v-for="task in tasks"
    :key="task.execution_id"
    class="pointer-events-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-2 curio-reading-size"
  >
    <div class="flex justify-between">
      {{ names[task.head.purpose] }}
      <button
        v-if="task.head.phase !== 'ended'"
        type="button"
        :disabled="busy[task.execution_id]"
        @click="stop(task.execution_id)"
      >
        停止
      </button>
    </div>
    <TimelineBlock
      v-for="row in blocks(task)"
      :key="row.id"
      :run="task.execution_id"
      :items="row.items"
      :ended="task.head.phase === 'ended'"
    />
  </div>
</template>
