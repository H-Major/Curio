<script lang="ts">
import type { InjectionKey, Ref } from 'vue';

export const composerToolsSideKey: InjectionKey<Ref<HTMLElement | undefined>> =
  Symbol('composerToolsSide');
</script>

<script setup lang="ts">
import { provide, ref } from 'vue';
import { Files, Gauge, Layers, Paperclip, Plus } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';

const open = defineModel<boolean>('open', { default: false });
const sideSlot = ref<HTMLElement>();
provide(composerToolsSideKey, sideSlot);
withDefaults(
  defineProps<{
    label?: string;
    disabled: boolean;
    triggerDisabled?: boolean;
    attachHint: string;
    materialsCount?: number;
    showQuota?: boolean;
  }>(),
  { showQuota: true },
);
const emit = defineEmits<{ attach: []; 'open-materials': []; escape: [event: KeyboardEvent] }>();
const actionClass =
  'flex h-11 w-full cursor-pointer items-center gap-2.5 rounded-[10px] px-3 enabled:hover:bg-[var(--bg-subtle)] focus-visible:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-50';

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
        :aria-label="label ?? '文件与用量'"
        :title="label ?? '文件与用量'"
        class="grid size-9 shrink-0 cursor-pointer place-items-center rounded-full text-[var(--accent-primary)] enabled:hover:bg-[var(--accent-primary-soft)] enabled:hover:text-[var(--accent-primary-hover)] focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-default aria-expanded:bg-[var(--accent-primary-soft)]"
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
        :aria-label="label ?? '文件与用量'"
        data-testid="composer-tools"
        @escape-key-down="emit('escape', $event)"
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
            <Paperclip :size="18" :stroke-width="1.75" aria-hidden="true" />
            添加文件
          </button>
          <button
            v-if="materialsCount !== undefined"
            type="button"
            data-testid="composer-materials-trigger"
            :class="actionClass"
            :title="`查看会话文件，共 ${materialsCount} 份可用`"
            @click="openMaterials"
          >
            <Files :size="18" :stroke-width="1.75" aria-hidden="true" />
            会话文件·{{ materialsCount }}
          </button>
          <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
          <div class="reading">
            <Layers :size="18" :stroke-width="1.75" aria-hidden="true" />
            上下文
            <div class="ml-auto text-xs"><slot name="context">—</slot></div>
          </div>
          <div v-if="showQuota && $slots.quota" class="reading">
            <Gauge :size="18" :stroke-width="1.75" aria-hidden="true" />
            额度余量
            <div class="ml-auto text-xs"><slot name="quota">—</slot></div>
          </div>
          <slot />
        </div>
        <div ref="sideSlot" class="contents" />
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
