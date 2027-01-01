<script setup lang="ts">
import { computed, ref } from 'vue';
import { formatDuration, stepKindLabel } from '@/engine/runDetails';
import { toolSummary } from '@/engine/timeline';
import { useTimelineElapsed } from '@/composables/useTimelineElapsed';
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
const group = computed(() => toolSummary(props.items, props.ended));
const current = computed(() => group.value?.current);
const elapsed = useTimelineElapsed(
  () => (current.value ? timelines.views[props.run]?.head : undefined),
  computed(() => !!current.value),
);
const duration = computed(() => formatDuration(group.value?.duration(elapsed.value)));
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
      v-if="group"
      type="button"
      class="block w-full cursor-pointer rounded-md px-2 text-left hover:bg-[var(--bg-subtle)]"
      :aria-expanded="open"
      @click="open = !open"
    >
      <span class="flex min-h-8 items-center gap-1.5 whitespace-nowrap">
        <SquareTerminal :size="16" aria-hidden="true" class="shrink-0" />
        <span class="text-sm font-medium">{{ current ? '执行中' : '执行详情' }}</span>
        <ChevronRight
          :size="14"
          aria-hidden="true"
          class="shrink-0 transition-transform duration-150 motion-reduce:transition-none"
          :class="{ 'rotate-90': open }"
        />
        <span class="ml-auto tabular-nums text-[var(--text-muted)]">{{ items.length }} 步</span>
        <span v-if="duration" class="ml-1 tabular-nums text-[var(--text-muted)]">{{
          duration
        }}</span>
      </span>
      <span v-if="current && !open" class="block truncate pb-1 pl-[22px]" :title="current.label">
        {{ current.label || stepKindLabel(current.kind) }}
      </span>
    </button>
    <div ref="groupBody" class="overflow-hidden">
      <div
        v-if="!group || open"
        :class="{ 'ml-4 border-l border-[var(--border-default)] pl-1': group }"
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
            <SquareTerminal :size="13" aria-hidden="true" />{{ item.body.label }} ·
            {{ labels[item.body.state] }}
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
