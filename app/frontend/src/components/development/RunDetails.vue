<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { ChevronRight, Terminal } from 'lucide-vue-next';
import { request, problem, type Events, type Question } from '@/api/development';
import { ApiError } from '@/api/errors';
import Button from '@/components/ui/Button.vue';
const props = defineProps<{ run: string; active: boolean }>();
const open = ref(false),
  loaded = ref(false),
  text = ref(''),
  error = ref('');
const questions = ref<Question[]>([]);
const answers = ref<Record<string, string>>({});
const pending = ref('');
const path = 'runs/' + encodeURIComponent(props.run);
const controller = new AbortController();
let reading = false;
async function refresh() {
  if (reading || loaded.value) return;
  reading = true;
  let cursor = 0;
  while (!controller.signal.aborted) {
    try {
      const page = await request<Events>(
        path + '/events',
        { cursor, wait: cursor > 0 },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      questions.value = page.questions;
      if (page.lost) text.value = '[仅显示最近的输出]\n';
      if (page.data) text.value = (text.value + page.data).slice(-1024 * 1024);
      cursor = page.cursor;
      if (page.done) {
        loaded.value = true;
        break;
      }
      if (!cursor) await new Promise((resolve) => setTimeout(resolve, 350));
    } catch (e) {
      if (controller.signal.aborted) return;
      if (e instanceof ApiError && e.status > 0 && e.status < 500 && e.status !== 429) {
        error.value = problem(e);
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
  }
  reading = false;
}
watch(
  () => props.active || open.value,
  (should) => {
    if (should) void refresh();
  },
  { immediate: true },
);
async function respond(q: Question, value: string) {
  if (pending.value) return;
  pending.value = q.id;
  error.value = '';
  try {
    await request(path + '/reply', { request_id: q.id, value });
    questions.value = questions.value.filter((item) => item.id !== q.id);
  } catch (e) {
    error.value = problem(e);
  } finally {
    pending.value = '';
  }
}
onBeforeUnmount(() => controller.abort());
</script>
<template>
  <div class="mt-3 clear-both text-xs">
    <button
      class="flex items-center gap-1.5 rounded-md py-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
      :aria-expanded="open"
      @click="open = !open"
    >
      <Terminal :size="14" />执行详情<ChevronRight :size="14" :class="{ 'rotate-90': open }" />
    </button>
    <pre
      v-if="open"
      class="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-[var(--bg-canvas)] p-3 font-mono leading-relaxed"
      >{{ text || (loaded ? '没有可用的执行记录' : '正在读取…') }}</pre>
    <div
      v-for="q of questions"
      :key="q.id"
      class="my-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 shadow-sm"
    >
      <pre class="max-h-48 overflow-auto whitespace-pre-wrap break-words">{{ q.title }}</pre>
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
    <p v-if="error" role="alert" class="text-[var(--status-danger)]">{{ error }}</p>
  </div>
</template>
