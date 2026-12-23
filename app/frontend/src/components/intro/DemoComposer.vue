<script setup lang="ts">
import { computed } from 'vue';
import { ArrowUp } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ComposerOptionsMenu from '@/components/workspace/ComposerOptionsMenu.vue';
import ComposerTools from '@/components/workspace/ComposerTools.vue';
import type { ResponseVerbosity } from '@/types/api';
import { demoEfforts, demoHarness, harnesses } from './harnesses';

defineProps<{ prompt?: string; shortcut?: string; showModel: boolean }>();
const emit = defineEmits<{ action: []; send: [] }>();
const model = defineModel<string>('model', { required: true });
const effort = defineModel<string | null>('effort', { required: true });
const verbosity = defineModel<ResponseVerbosity>('verbosity', { required: true });
const harness = computed(() => harnesses.find((item) => item.models.includes(model.value))!);
const models = computed(() =>
  harness.value.models.map((id) => ({
    id,
    label: id,
    available: true,
    supports_effort: true,
    efforts: demoEfforts,
  })),
);
function changeHarness(id: string) {
  if (id !== harness.value.icon_key) model.value = demoHarness(id).models[0];
}
</script>

<template>
  <div class="composer-surface mx-auto max-w-[var(--reading-max-width)]">
    <p v-if="showModel" class="px-2 pt-1 pb-2 text-xs text-[var(--text-secondary)]" role="status">
      {{ harness.display_name }} · {{ model }}
    </p>
    <div class="flex flex-wrap items-center gap-2">
      <ComposerTools disabled attach-hint="预览不支持上传附件" />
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
          v-model:model="model"
          v-model:effort="effort"
          v-model:verbosity="verbosity"
          initialized
          can-change-harness
          :disabled="false"
          :saving="false"
          :harness-id="harness.icon_key"
          :harness-ids="harnesses.map((item) => item.icon_key)"
          :harness-label="(id) => demoHarness(id).display_name"
          :harness-icon-key="(id) => demoHarness(id).icon_key"
          :models="models"
          @update:harness-id="changeHarness"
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

@container (width < 28rem) {
  .prompt {
    order: -1;
    flex-basis: 100%;
    padding: 0.25rem 0.5rem 0;
  }
}
</style>
