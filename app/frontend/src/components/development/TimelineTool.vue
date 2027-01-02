<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useTimelineStore } from '@/stores/timeline';
import { recoverRead } from '@/lib/readRecovery';
import type { ToolBody, ToolDetail } from '@/types/timeline';
import type { TraceStep } from '@/lib/development';
import RunDetailsStep from './RunDetailsStep.vue';

const props = defineProps<{ run: string; itemId: string; tool: ToolBody; ended: boolean }>();
const timelines = useTimelineStore();
const expanded = ref(false);
const detail = ref<ToolDetail>();
const notice = ref('');
const step = computed<TraceStep>(() => {
  const diffs = detail.value?.diffs ?? [];
  const tool = props.tool;
  const status =
    props.ended && ['pending', 'in_progress'].includes(tool.state) ? 'unconfirmed' : tool.state;
  return {
    id: props.itemId,
    kind: tool.kind,
    title: tool.label,
    status,
    duration_ms: tool.duration_ms,
    exit_code: tool.exit_code,
    command: detail.value?.command,
    locations: [],
    diffs,
    additions: diffs.reduce((n, d) => n + d.additions, 0),
    deletions: diffs.reduce((n, d) => n + d.deletions, 0),
    output: notice.value || detail.value?.text || '',
    output_truncated: detail.value?.truncated,
  };
});
watch([expanded, () => props.tool.detail_revision], async ([open, revision], _, cleanup) => {
  if (!open || detail.value?.revision === revision) return;
  const controller = new AbortController();
  const live = () => !controller.signal.aborted;
  cleanup(() => controller.abort());
  if (!detail.value) notice.value = '正在读取…';
  try {
    const read = (offset: number) =>
      recoverRead(
        () =>
          timelines.readToolDetail(props.run, props.itemId, revision, offset, controller.signal),
        live,
      );
    const first = await read(0);
    if (first.next && live()) {
      const more = await read(first.next);
      if (more.revision === first.revision) first.text += more.text;
    }
    if (live()) {
      detail.value = first;
      notice.value = !first.text && !first.command && !first.diffs.length ? '暂无输出' : '';
    }
  } catch {
    if (live()) notice.value = '详细输出已不可用，已保留步骤摘要。';
  }
});
</script>

<template>
  <RunDetailsStep :step="step" lazy @expand="expanded = $event" />
</template>
