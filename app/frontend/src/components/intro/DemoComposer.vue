<script setup lang="ts">
import { computed } from 'vue';
import { ArrowUp } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ComposerOptionsMenu from '@/components/workspace/ComposerOptionsMenu.vue';
import ComposerTools from '@/components/workspace/ComposerTools.vue';
import type { ResponseVerbosity } from '@/types/api';
import { demoHarness, demoHarnesses, harnessForModel } from './harnesses';

defineProps<{ prompt?: string; shortcut?: string; showModel: boolean; contextRemaining: number }>();
const emit = defineEmits<{ action: []; send: [] }>();
const model = defineModel<string>('model', { required: true });
const effort = defineModel<string | null>('effort', { required: true });
const verbosity = defineModel<ResponseVerbosity>('verbosity', { required: true });
const harness = computed(() => harnessForModel(model.value));
const current = computed(() => harness.value.models.find((m) => m.id === model.value)!);

function changeHarness(id: string) {
  if (id === harness.value.icon_key) return;
  model.value = demoHarness(id).models[0].id;
  effort.value = null;
}

function changeModel(id: string) {
  const next = harness.value.models.find((m) => m.id === id);
  if (!next) return;
  if (!next.efforts.some((level) => level.value === effort.value)) effort.value = null;
  model.value = id;
}
</script>

<template>
  <div class="composer-surface mx-auto max-w-[var(--reading-max-width)]">
    <p v-if="showModel" class="px-2 pt-1 pb-2 text-xs text-[var(--text-secondary)]" role="status">
      {{ harness.display_name }} · {{ model }}
    </p>
    <div class="flex flex-wrap items-center gap-2">
      <ComposerTools disabled attach-hint="预览不支持上传附件">
        <template #context>
          <span
            class="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2 py-0.5 tabular-nums"
            :title="`模型上下文窗口 ${current.contextWindow} tokens，示例剩余容量 ${contextRemaining}%`"
          >
            <span
              class="ring-meter"
              role="progressbar"
              aria-label="上下文窗口剩余容量"
              :aria-valuenow="contextRemaining"
              :style="{ '--remaining': contextRemaining + '%' }"
            />
            {{ current.contextWindow }} · 剩余 {{ contextRemaining }}%
          </span>
        </template>
        <template #quota>
          <span class="inline-flex gap-2 tabular-nums">
            示例
            <span class="font-medium text-[var(--status-success)]">{{ harness.quota }}%</span>
          </span>
        </template>
      </ComposerTools>
      <p v-if="prompt" class="prompt flex-1">{{ prompt }}</p>
      <button
        v-else
        class="flex-1 cursor-pointer truncate text-left text-[var(--text-muted)]"
        :class="{ 'text-sm': shortcut }"
        :aria-label="shortcut ?? '填入示例追问'"
        @click="emit('action')"
      >
        {{ shortcut ?? '输入你的问题…' }}
      </button>
      <div class="ml-auto flex min-w-0 items-center gap-2">
        <ComposerOptionsMenu
          :model="model"
          v-model:effort="effort"
          v-model:verbosity="verbosity"
          initialized
          can-change-harness
          :disabled="false"
          :saving="false"
          :harness-id="harness.icon_key"
          :harness-ids="demoHarnesses.map((item) => item.icon_key)"
          :harness-label="(id) => demoHarness(id).display_name"
          :harness-icon-key="(id) => demoHarness(id).icon_key"
          :models="harness.models"
          @update:harness-id="changeHarness"
          @update:model="changeModel"
        />
        <Button
          v-if="prompt"
          size="icon"
          class="size-9 rounded-full"
          aria-label="发送示例问题"
          @click="emit('send')"
        >
          <ArrowUp :size="20" :stroke-width="2.5" aria-hidden="true" />
        </Button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.composer-surface {
  container-type: inline-size;
  font-size: var(--composer-font-size);
}

.ring-meter {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  background: conic-gradient(var(--status-success) var(--remaining), var(--border-default) 0);
  mask: radial-gradient(closest-side, transparent 68%, black 75%);
}

@container (width < 28rem) {
  .prompt {
    order: -1;
    flex-basis: 100%;
    padding: 0.25rem 0.5rem 0;
  }
}
</style>
