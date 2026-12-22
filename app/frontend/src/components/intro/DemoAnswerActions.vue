<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { Check, ChevronLeft, Copy, Ellipsis, GitBranchPlus, Info } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import Button from '@/components/ui/Button.vue';
import { copyToClipboard } from '@/lib/utils';
import { harnesses } from './harnesses';

const props = defineProps<{ text: string; model: string; canBranch?: boolean }>();
const emit = defineEmits<{ branch: [] }>();
const details = ref(false);
const feedback = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;

async function copy() {
  feedback.value = (await copyToClipboard(props.text).catch(() => false)) ? '已复制' : '请手动复制';
  clearTimeout(timer);
  timer = setTimeout(() => (feedback.value = ''), 1800);
}
onBeforeUnmount(() => clearTimeout(timer));
</script>

<template>
  <div role="group" aria-label="回答快捷操作" class="-ml-2 flex items-center gap-0.5 pt-2">
    <Button variant="ghost" size="icon" aria-label="复制" title="复制" @click="copy">
      <Check v-if="feedback === '已复制'" :size="17" class="text-[var(--status-success)]" />
      <Copy v-else :size="17" :stroke-width="1.75" />
    </Button>
    <Button
      v-if="canBranch"
      variant="ghost"
      size="icon"
      aria-label="新建分支"
      title="新建分支"
      @mousedown.prevent
      @click="emit('branch')"
    >
      <GitBranchPlus :size="17" :stroke-width="1.75" />
    </Button>
    <PopoverRoot @update:open="details = false">
      <PopoverTrigger as-child>
        <Button
          variant="ghost"
          size="icon"
          aria-label="更多操作"
          title="更多操作"
          class="aria-expanded:bg-[var(--bg-subtle)]"
        >
          <Ellipsis :size="18" />
        </Button>
      </PopoverTrigger>
      <PopoverPortal>
        <PopoverContent
          side="top"
          align="start"
          :side-offset="6"
          :collision-padding="12"
          hide-when-detached
          :aria-label="details ? '回答详情' : '更多操作'"
          class="z-50 max-w-[calc(100vw-1.5rem)] rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
          :class="details ? 'w-64 p-3' : 'w-44 p-1.5'"
          @escape-key-down="
            (event) => {
              if (details) {
                event.preventDefault();
                details = false;
              }
            }
          "
        >
          <Button
            variant="ghost"
            class="w-full justify-start gap-2 rounded-xl"
            @click="details = !details"
          >
            <ChevronLeft v-if="details" :size="16" /><Info v-else :size="16" />
            {{ details ? '回答详情' : '详情' }}
          </Button>
          <dl
            v-if="details"
            class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 p-2 [&_dt]:text-[var(--text-secondary)]"
          >
            <dt>Harness</dt>
            <dd>{{ harnesses.find((item) => item.models.includes(model))?.display_name }}</dd>
            <dt>模型</dt>
            <dd>{{ model }}</dd>
          </dl>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>
    <span v-if="feedback" role="status" class="text-xs text-[var(--text-secondary)]">{{
      feedback
    }}</span>
  </div>
</template>
