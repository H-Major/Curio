<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
import type { ResponseVerbosity } from '@/types/api';

import { MessagesSquare, List, Files, Gauge, Layers, Paperclip, Plus, Text } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';

const tr = useDisplayText();

const open = defineModel<boolean>('open', { default: false });
withDefaults(
  defineProps<{
    label?: string;
    mobileAnchor?: HTMLElement;
    disabled: boolean;
    triggerDisabled?: boolean;
    attachHint: string;
    materialsCount?: number;
    sessions?: boolean;
    manageSessions?: boolean;
    showQuota?: boolean;
    verbosity?: ResponseVerbosity;
    verbosityDisabled?: boolean;
  }>(),
  {
    showQuota: true,
    label: undefined,
    mobileAnchor: undefined,
    materialsCount: undefined,
    verbosity: undefined,
  },
);
const emit = defineEmits<{
  sessions: [manage: boolean];
  attach: [];
  'open-materials': [];
  'update:verbosity': [value: ResponseVerbosity];
}>();
const triggerClass =
  'grid size-9 shrink-0 cursor-pointer place-items-center rounded-full text-[var(--text-primary)] transition-colors enabled:hover:bg-[var(--bg-subtle)] disabled:cursor-default aria-expanded:bg-[var(--bg-subtle)] focus-visible:outline-[var(--text-primary)]';
const actionClass =
  'tool-row w-full cursor-pointer rounded-[var(--radius-md)] transition-colors enabled:hover:bg-[var(--bg-subtle)] focus-visible:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-50';

function openSessions(manage: boolean) {
  open.value = false;
  emit('sessions', manage);
}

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
        :aria-label="label ?? tr('输入工具')"
        :title="label ?? tr('输入工具')"
        :class="triggerClass"
      >
        <Plus :size="23" :stroke-width="1.9" aria-hidden="true" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="top"
        :reference="mobileAnchor"
        :align="mobileAnchor ? 'center' : 'start'"
        :side-offset="mobileAnchor ? 0 : 8"
        :data-composer-aligned="mobileAnchor ? '' : undefined"
        :collision-padding="12"
        hide-when-detached
        :aria-label="label ?? tr('输入工具')"
        data-testid="composer-tools"
        class="composer-options-popover group/popover relative z-50 w-[17rem] text-[var(--text-primary)]"
      >
        <div
          data-testid="composer-tools-main"
          class="tools w-full overflow-y-auto overscroll-contain rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] shadow-[var(--shadow-popover)]"
        >
          <div class="tool-row reading">
            <Layers class="composer-menu-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
            {{ tr('上下文') }}
            <div class="ml-auto text-xs"><slot name="context">—</slot></div>
          </div>
          <div v-if="showQuota && $slots.quota" class="tool-row reading">
            <Gauge class="composer-menu-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
            {{ tr('额度余量') }}
            <div class="ml-auto text-xs"><slot name="quota">—</slot></div>
          </div>
          <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
          <div
            v-if="verbosity !== undefined"
            role="group"
            :aria-label="tr('回答篇幅')"
            class="tool-row"
          >
            <Text
              class="composer-menu-icon shrink-0"
              :size="18"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            <div class="segments flex min-w-0 flex-1 rounded-full p-0.5">
              <button
                v-for="option in RESPONSE_VERBOSITY_OPTIONS"
                :key="option.value"
                type="button"
                class="h-8 min-w-0 flex-auto truncate rounded-full transition-colors"
                :data-testid="`verbosity-option-${option.value}`"
                :title="tr(option.description)"
                :aria-pressed="verbosity === option.value"
                :disabled="verbosityDisabled"
                @click="emit('update:verbosity', option.value)"
              >
                {{ tr(option.label) }}
              </button>
            </div>
          </div>
          <button
            v-if="manageSessions"
            type="button"
            :class="actionClass"
            @click="openSessions(true)"
          >
            <List class="composer-menu-icon" :size="18" :stroke-width="1.75" />已引用的会话
          </button>
          <button
            v-if="sessions"
            type="button"
            :class="actionClass"
            :disabled="triggerDisabled"
            aria-haspopup="dialog"
            @click="openSessions(false)"
          >
            <MessagesSquare class="composer-menu-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
            引用会话
          </button>
          <button
            v-if="materialsCount !== undefined"
            type="button"
            data-testid="composer-materials-trigger"
            :class="actionClass"
            :title="`查看会话文件，共 ${materialsCount} 份可用`"
            @click="openMaterials"
          >
            <Files class="composer-menu-icon" :size="18" :stroke-width="1.75" aria-hidden="true" />
            {{ tr('会话文件·') }}{{ materialsCount }}
          </button>
          <button
            type="button"
            data-testid="composer-attach-button"
            :disabled="disabled"
            :title="attachHint"
            :class="actionClass"
            @click="attach"
          >
            <Paperclip
              class="composer-menu-icon"
              :size="18"
              :stroke-width="1.75"
              aria-hidden="true"
            />
            {{ tr('添加文件') }}
          </button>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
.tools {
  display: flex;
  flex-direction: column;
  aspect-ratio: 8 / 9;
  max-height: var(--reka-popover-content-available-height, 80dvh);
  padding: 0.375em;
}
.tool-row {
  display: flex;
  flex: 1 0 auto;
  align-items: center;
  gap: 0.625em;
  padding: 0 0.75em;
  min-height: max(40px, 2.75em);
}
.reading {
  min-height: 2.5em;
  color: var(--text-secondary);
}
.segments {
  background: color-mix(in srgb, var(--text-primary) 7%, var(--bg-surface));
}
.segments button {
  font-size: calc(var(--text-sm) - 0.0625rem);
  color: var(--text-secondary);
}
.segments button:enabled:hover {
  color: var(--text-primary);
}
.segments button[aria-pressed='true'] {
  background: var(--bg-surface);
  color: var(--text-primary);
  font-weight: 500;
  box-shadow: 0 1px 4px rgb(0 0 0 / 15%);
}
</style>
