<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { MessagesSquare, List, Files, Gauge, Layers, Paperclip, Plus } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';

const tr = useDisplayText();

const open = defineModel<boolean>('open', { default: false });
withDefaults(
  defineProps<{
    label?: string;
    disabled: boolean;
    triggerDisabled?: boolean;
    attachHint: string;
    materialsCount?: number;
    sessions?: boolean;
    manageSessions?: boolean;
    showQuota?: boolean;
  }>(),
  { showQuota: true, label: undefined, materialsCount: undefined },
);
const emit = defineEmits<{ sessions: [manage: boolean]; attach: []; 'open-materials': [] }>();
const actionClass =
  'flex h-11 w-full cursor-pointer items-center gap-2.5 rounded-[var(--radius-md)] px-3 transition-colors enabled:hover:bg-[var(--bg-subtle)] focus-visible:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-50';

function attach() {
  open.value = false;
  // 保留原始点击的用户激活，直接打开系统文件选择器。
  emit('attach');
}

function openMaterials() {
  open.value = false;
  emit('open-materials');
}
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverTrigger as-child>
      <button
        type="button"
        data-testid="composer-toggle"
        :disabled="triggerDisabled"
        :aria-label="label ?? tr('文件与用量')"
        :title="label ?? tr('文件与用量')"
        class="grid size-9 shrink-0 cursor-pointer place-items-center rounded-full text-[var(--accent-primary)] transition-colors enabled:hover:bg-[var(--accent-primary-soft)] enabled:hover:text-[var(--accent-primary-hover)] disabled:cursor-default aria-expanded:bg-[var(--accent-primary-soft)]"
      >
        <Plus :size="22" :stroke-width="1.9" aria-hidden="true" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="top"
        align="start"
        :side-offset="8"
        :collision-padding="12"
        hide-when-detached
        :aria-label="label ?? tr('文件与用量')"
        data-testid="composer-tools"
        class="composer-options-popover group/popover relative z-50 w-[15.125rem] max-w-[calc(100vw-1.5rem)] text-sm text-[var(--text-primary)]"
      >
        <div
          data-testid="composer-tools-main"
          class="w-full overflow-y-auto overscroll-contain rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
          style="max-height: var(--reka-popover-content-available-height)"
        >
          <button
            type="button"
            data-testid="composer-attach-button"
            :disabled="disabled"
            :title="attachHint"
            :class="actionClass"
            @click="attach"
          >
            <Paperclip
              class="max-[960px]:size-[20px]"
              :size="18"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            {{ tr('添加文件') }}
          </button>
          <button
            v-if="materialsCount !== undefined"
            type="button"
            data-testid="composer-materials-trigger"
            :class="actionClass"
            :title="`查看会话文件，共 ${materialsCount} 份可用`"
            @click="openMaterials"
          >
            <Files
              class="max-[960px]:size-[20px]"
              :size="18"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            {{ tr('会话文件·') }}{{ materialsCount }}
          </button>
          <button
            v-if="sessions"
            type="button"
            :class="actionClass"
            @click="
              open = false;
              emit('sessions', false);
            "
          >
            <MessagesSquare :size="18" :stroke-width="1.75" />引用会话
          </button>
          <button
            v-if="manageSessions"
            type="button"
            :class="actionClass"
            @click="
              open = false;
              emit('sessions', true);
            "
          >
            <List :size="18" :stroke-width="1.75" />已引用的会话
          </button>
          <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
          <div class="reading">
            <Layers
              class="max-[960px]:size-[20px]"
              :size="18"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            {{ tr('上下文') }}
            <div class="ml-auto text-xs"><slot name="context">—</slot></div>
          </div>
          <div v-if="showQuota && $slots.quota" class="reading">
            <Gauge
              class="max-[960px]:size-[20px]"
              :size="18"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            {{ tr('额度余量') }}
            <div class="ml-auto text-xs"><slot name="quota">—</slot></div>
          </div>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
.reading {
  display: flex;
  align-items: center;
  gap: 0.625rem;
  padding: 0 0.75rem;
  min-height: 2.5rem;
  color: var(--text-secondary);
}
</style>
