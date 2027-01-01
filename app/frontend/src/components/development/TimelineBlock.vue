<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRunDetailsMotion } from '@/composables/useRunDetailsMotion';
import { ChevronRight, Loader2, Check, SquareTerminal } from 'lucide-vue-next';
import { getApiClient } from '@/api/transport';
import { generateUuid } from '@/lib/utils';
import { useTimelineStore } from '@/stores/timeline';
import { useRightSidebar } from '@/composables/useRightSidebar';
import type { Item } from '@/types/timeline';
import TimelineTool from './TimelineTool.vue';
import TimelineImage from './TimelineImage.vue';
import TimelineQuestion from './TimelineQuestion.vue';

const props = defineProps<{ run: string; items: Item[]; ended: boolean }>();
const api = getApiClient();
const timelines = useTimelineStore();
const sidebar = useRightSidebar();
const open = ref(false);
const groupBody = useRunDetailsMotion(() => (open.value ? 'open' : 'closed'));
const stopping = ref(false);
const issue = ref('');
const running = computed(
  () =>
    !props.ended &&
    props.items.some((i) => i.kind === 'tool' && ['pending', 'in_progress'].includes(i.body.state)),
);
const labels = {
  running: '运行中',
  waiting_user: '等待答复',
  stopping: '停止中',
  cancelled: '已取消',
  failed: '失败',
  interrupted: '已中断',
  unconfirmed: '结果未确认',
  completed: '已完成',
};
async function stop(id: string) {
  stopping.value = true;
  try {
    await api.execution!(props.run, 'jobs/' + encodeURIComponent(id) + '/stop', {
      operation_id: generateUuid(),
    });
  } catch {
    issue.value = '停止结果待核实';
  }
  await timelines.sync(props.run);
}
</script>

<template>
  <div class="min-w-0 text-xs leading-5 text-[var(--text-secondary)]" data-timeline-block>
    <button
      v-if="items.length > 1"
      type="button"
      class="flex min-h-8 items-center gap-2 rounded-md px-2 hover:bg-[var(--bg-subtle)]"
      :aria-expanded="open"
      @click="open = !open"
    >
      <Loader2 v-if="running" class="motion-safe:animate-spin" :size="13" />
      {{ running ? '正在读取和搜索' : '读取和搜索' }} · {{ items.length }} 项
      <ChevronRight :size="13" aria-hidden="true" class="shrink-0" :class="{ 'rotate-90': open }" />
    </button>
    <div ref="groupBody" class="overflow-hidden">
      <div
        v-show="items.length === 1 || open"
        :class="{ 'ml-3 border-l border-[var(--border-default)] pl-2': items.length > 1 }"
      >
        <template v-for="item in items" :key="item.item_id">
          <TimelineTool
            v-if="item.kind === 'tool'"
            :tool="item.body"
            :run="run"
            :item-id="item.item_id"
            :ended="ended"
          />
          <TimelineImage v-else-if="item.kind === 'image'" :run="run" :image="item.body" />
          <TimelineQuestion
            v-else-if="item.kind === 'interaction'"
            :run="run"
            :request="item.body"
          />
          <details v-else-if="item.kind === 'plan'" class="px-2 py-1">
            <summary class="cursor-pointer">
              计划 · {{ item.body.entries.filter((i) => i.state === 'completed').length }} /
              {{ item.body.entries.length }}
            </summary>
            <div v-for="(task, n) in item.body.entries" :key="n" class="flex gap-2 py-1">
              <Check v-if="task.state === 'completed'" :size="14" /><Loader2
                v-else-if="!ended && task.state === 'in_progress'"
                :size="14"
                class="motion-safe:animate-spin"
              /><span v-else>{{ n + 1 }}.</span>{{ task.label }}
            </div>
          </details>
          <div
            v-else-if="item.kind === 'background' || item.kind === 'agent'"
            class="flex flex-wrap items-center gap-2 p-2"
          >
            <SquareTerminal :size="13" aria-hidden="true" />{{ item.body.label }} · {{ labels[item.body.state] }}
            <template v-if="item.body.role === 'independent' && item.body.state === 'running'">
              <button
                v-if="sidebar?.project.value"
                type="button"
                class="text-[var(--accent-primary)]"
                @click="sidebar.show('terminal')"
              >
                查看终端
              </button>
              <button type="button" :disabled="stopping" @click="stop(item.body.job_id)">
                停止
              </button>
              {{ issue }}
            </template>
          </div>
          <div v-else-if="item.kind === 'notice'">{{ item.body.label }}</div>
          <details v-else-if="item.kind === 'text'">
            <summary>过程摘要</summary>
            {{ item.body.text }}
          </details>
        </template>
      </div>
    </div>
  </div>
</template>
