<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { ref, shallowRef, watch } from 'vue';
import { ChevronRight, History } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useLatestRead } from '@/composables/useLatestRead';
import { useDevelopment,problem, type GitHistory, type Notice} from '@/lib/development';
const {files} = useDevelopment();
import { formatRelativeTime, formatDateTime } from '@/lib/utils';
import type { Project } from '@/types/api';
import ActionNotice from './ActionNotice.vue';
import GitRows from './GitRows.vue';

const props = defineProps<{ project: Project; head: string }>();
const expanded = ref(false);
const commits = shallowRef<GitHistory['commits']>([]);
const offset = ref<number | null>(0);
const error = ref<Notice>();
const { read, reading, cancel } = useLatestRead();

async function load() {
  if (!props.head || reading.value || offset.value === null) return;
  error.value = undefined;
  const request = { revision: props.head, offset: offset.value };
  try {
    const page = await read((signal) =>
      files<GitHistory>(props.project, 'history', request, signal),
    );
    if (!page) return;
    commits.value = [...commits.value, ...page.commits];
    offset.value = page.next_offset;
  } catch (e) {
    error.value = problem(e);
  }
}
watch(
  () => props.head,
  () => {
    cancel();
    commits.value = [];
    offset.value = 0;
    error.value = undefined;
    if (expanded.value) void load();
  },
);
function toggle() {
  expanded.value = !expanded.value;
  if (!expanded.value) cancel();
  else if (!commits.value.length) void load();
}
</script>
<template>
  <section>
    <button
      class="flex h-10 w-full items-center gap-2 text-sm font-medium hover:text-[var(--accent-primary)]"
      :aria-expanded="expanded"
      @click="toggle"
    >
      <ChevronRight :size="15" :class="{ 'rotate-90': expanded }" />
      <History :size="16" /> {{ tr('提交历史') }}
      <PulseDots v-if="reading" />
    </button>
    <div v-if="expanded" class="space-y-2 pb-3">
      <p v-if="!head" class="pl-6 text-xs text-[var(--text-muted)]">暂无提交</p>
      <GitRows v-else v-slot="{ row }" :rows="commits" :height="54" class="max-h-[46dvh]">
        <div
          class="relative ml-3 flex h-[54px] flex-col justify-center gap-1 border-l border-[var(--border-default)] pl-4"
        >
          <span
            class="absolute -left-[4.5px] top-4 size-2 rounded-full bg-[var(--accent-primary)]"
          />
          <p class="truncate text-[13px] font-medium" :title="row.title">{{ row.title }}</p>
          <div class="flex items-center gap-2 text-xs text-[var(--text-muted)]">
            <code class="text-[var(--accent-primary)]">{{ row.hash }}</code>
            <span class="truncate" :title="row.author">{{ row.author }}</span>
            <time class="ml-auto shrink-0" :datetime="row.date" :title="formatDateTime(row.date)">
              {{ formatRelativeTime(row.date) }}
            </time>
          </div>
        </div>
      </GitRows>
      <ActionNotice :notice="error" />
      <Button
        v-if="head && offset !== null && !reading"
        variant="ghost"
        size="xs"
        class="w-full"
        @click="load"
      >
        {{ error ? '重新读取' : '显示更早的提交' }}
      </Button>
    </div>
  </section>
</template>
