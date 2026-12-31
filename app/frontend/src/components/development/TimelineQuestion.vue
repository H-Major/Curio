<script setup lang="ts">
import { ref, onBeforeUnmount, watch } from 'vue';
import { getApiClient } from '@/api/transport';
import { generateUuid } from '@/lib/utils';
import { recoverRead } from '@/lib/readRecovery';
import { useTimelineStore } from '@/stores/timeline';
import type { InteractionBody, InteractionDetail } from '@/types/timeline';
import Button from '@/components/ui/Button.vue';

const props = defineProps<{ run: string; request: InteractionBody }>();
const api = getApiClient();
const timelines = useTimelineStore();
const detail = ref<InteractionDetail>();
const answers = ref<Record<string, string | string[]>>({});
const sending = ref(false);
const issue = ref('');
const ctrl = new AbortController();
const path = 'interactions/' + encodeURIComponent(props.request.interaction_id);
watch(
  () => props.request.state,
  async (state) => {
    if (state !== 'open') return;
    try {
      const data = await recoverRead(
        () => api.execution!<InteractionDetail>(props.run, path, undefined, ctrl.signal),
        () => !ctrl.signal.aborted,
      );
      for (const f of data.fields) if (f.kind === 'multiple') answers.value[f.id] = [];
      detail.value = data;
    } catch {
      issue.value = '问题已结束或暂时无法读取';
    }
  },
  { immediate: true },
);
onBeforeUnmount(() => ctrl.abort());
async function send() {
  if (sending.value) return;
  sending.value = true;
  try {
    await api.execution!(props.run, path + '/reply', {
      operation_id: generateUuid(),
      answers: answers.value,
    });
  } catch {
    issue.value = '正在核实应答状态';
  }
  await timelines.sync(props.run);
}
</script>

<template>
  <form
    v-if="request.state === 'open'"
    class="my-2 grid gap-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 text-sm text-[var(--text-primary)]"
    @submit.prevent="send"
  >
    <div class="whitespace-pre-wrap break-words font-medium">
      {{ detail?.prompt || request.title }}
    </div>
    <fieldset
      v-for="field in detail?.fields"
      :key="field.id"
      :disabled="sending"
      class="grid gap-1"
    >
      <legend v-if="field.label !== request.title" class="mb-1">{{ field.label }}</legend>
      <textarea
        v-if="field.kind === 'text'"
        v-model="answers[field.id]"
        :required="field.required"
        :aria-label="field.label"
        class="rounded border border-[var(--border-default)] p-2"
        rows="2"
      />
      <label v-for="choice in field.choices" :key="choice.id" class="flex items-center gap-2 py-1">
        <input
          v-model="answers[field.id]"
          :type="field.kind === 'single' ? 'radio' : 'checkbox'"
          :required="field.required && field.kind === 'single'"
          :name="request.interaction_id + field.id"
          :value="choice.id"
        />{{ choice.label }}
      </label>
    </fieldset>
    <p v-if="issue">{{ issue }}</p>
    <Button
      v-if="detail?.can_reply"
      type="submit"
      size="sm"
      class="justify-self-start"
      :disabled="sending"
      >{{ sending ? '已提交' : '提交' }}</Button
    >
  </form>
  <span v-else
    >{{ request.title }} ·
    {{
      request.state === 'answered' ? '已答复' : request.state === 'expired' ? '已过期' : '已关闭'
    }}</span
  >
</template>
