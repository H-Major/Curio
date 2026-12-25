<script setup lang="ts">
import { nextTick, ref, watch } from 'vue';
import { ChevronRight, SquareTerminal } from 'lucide-vue-next';
import { request, problem, type Events, type Question, type Notice } from '@/lib/development';
import { ApiError } from '@/lib/errorMessages';
import { interruptedRead } from '@/lib/readRecovery';
import PulseDots from '@/components/ui/PulseDots.vue';
import ActionNotice from './ActionNotice.vue';
import Button from '@/components/ui/Button.vue';
const props = defineProps<{ run: string; active: boolean }>();
const open = ref(false),
  loaded = ref(false),
  text = ref(''),
  error = ref<Notice>();
const reconnecting = ref(false);
let unconfirmed = '';
const questions = ref<Question[]>([]);
const answers = ref<Record<string, string>>({});
const pending = ref('');
const path = 'runs/' + encodeURIComponent(props.run);
let cursor = 0;
const output = ref<HTMLPreElement>();
watch([open, text], async () => {
  if (!open.value) return;
  // 在输出追加前判断是否仍在底部，避免打断上翻阅读。
  const el = output.value;
  if (el && el.scrollHeight - el.clientHeight - el.scrollTop > 1) return;
  await nextTick();
  if (output.value) output.value.scrollTop = output.value.scrollHeight;
});

async function refresh(signal: AbortSignal) {
  error.value = undefined;
  while (!signal.aborted) {
    try {
      const page = await request<Events>(path + '/events', { cursor, wait: cursor > 0 }, signal);
      if (signal.aborted) return;
      reconnecting.value = false;
      questions.value = page.questions;
      if (unconfirmed && !page.questions.some((item) => item.id === unconfirmed)) {
        unconfirmed = '';
        error.value = undefined;
      }
      if (page.lost) text.value = '[仅显示最近的输出]\n';
      if (page.data) text.value = (text.value + page.data).slice(-1024 * 1024);
      cursor = page.cursor;
      if (page.done) {
        loaded.value = true;
        break;
      }
      if (!cursor) await new Promise((resolve) => setTimeout(resolve, 350));
    } catch (e) {
      if (signal.aborted) return;
      if (!interruptedRead(e) && !(e instanceof ApiError && e.status === 429)) {
        reconnecting.value = false;
        error.value = problem(e);
        break;
      }
      reconnecting.value = true;
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
  }
}
watch(
  () => props.active || open.value,
  (should, _, cleanup) => {
    if (!should) {
      questions.value = [];
      error.value = undefined;
      return;
    }
    if (loaded.value) return;
    const controller = new AbortController();
    cleanup(() => controller.abort());
    void refresh(controller.signal);
  },
  { immediate: true },
);
async function respond(q: Question, value: string) {
  if (pending.value) return;
  pending.value = q.id;
  error.value = undefined;
  unconfirmed = '';
  try {
    await request(path + '/reply', { request_id: q.id, value });
    questions.value = questions.value.filter((item) => item.id !== q.id);
  } catch (e) {
    if (interruptedRead(e)) {
      if (!questions.value.some((item) => item.id === q.id)) return;
      unconfirmed = q.id;
    }
    error.value = problem(e, '尚未确认回复结果，请核对当前请求。');
  } finally {
    pending.value = '';
  }
}
</script>
<template>
  <div class="mt-3 clear-both text-xs">
    <button
      type="button"
      class="group inline-flex cursor-pointer items-center gap-1.5 rounded-md py-1 transition-colors duration-150 motion-reduce:transition-none"
      :class="
        open
          ? 'text-[var(--text-primary)]'
          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
      "
      :aria-expanded="open"
      @click="open = !open"
    >
      <SquareTerminal
        :size="15"
        :stroke-width="1.75"
        aria-hidden="true"
        class="shrink-0 text-[var(--run-details-icon)] transition-[color,scale] duration-150 group-hover:text-[var(--run-details-icon-hover)] motion-reduce:transition-none"
      /><span>执行详情</span
      ><ChevronRight
        :size="14"
        :stroke-width="1.75"
        aria-hidden="true"
        class="shrink-0 transition-[transform,color,scale] duration-150 motion-reduce:transition-none"
        :class="
          open
            ? 'rotate-90 text-[var(--text-secondary)]'
            : 'text-[var(--text-muted)] group-hover:text-[var(--text-secondary)]'
        "
      />
    </button>
    <div
      v-if="open && !loaded && !error && (!text || reconnecting)"
      role="status"
      aria-label="正在读取执行详情"
      class="p-2 text-[var(--text-secondary)]"
    >
      <PulseDots />
    </div>
    <pre
      v-if="open && (text || loaded)"
      ref="output"
      class="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-[var(--bg-canvas)] p-3 font-mono leading-relaxed"
      >{{ text || '没有可用的执行记录' }}</pre>
    <div
      v-for="q of questions"
      :key="q.id"
      class="my-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 shadow-sm"
    >
      <pre class="max-h-48 overflow-auto whitespace-pre-wrap break-words">{{ q.title }}</pre>
      <PulseDots v-if="pending === q.id" class="mt-2 text-[var(--text-secondary)]" />
      <form v-if="q.text" class="mt-2 flex gap-2" @submit.prevent="respond(q, answers[q.id] || '')">
        <input
          v-model="answers[q.id]"
          aria-label="回复 Harness"
          class="min-w-0 flex-1 bg-[var(--bg-canvas)] px-2 text-base"
        /><Button type="submit" size="sm" :disabled="!!pending">提交</Button>
      </form>
      <div v-else class="mt-2 flex flex-wrap gap-2">
        <Button
          v-for="item in q.options"
          :key="item.id"
          size="sm"
          variant="outline"
          :disabled="!!pending"
          @click="respond(q, item.id)"
          >{{ item.label }}</Button
        >
      </div>
    </div>
    <ActionNotice :notice="error" />
  </div>
</template>
