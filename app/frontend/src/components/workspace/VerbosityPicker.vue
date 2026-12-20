<script setup lang="ts">
import { computed, ref } from 'vue';
import { Check, ChevronDown, SlidersHorizontal } from 'lucide-vue-next';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/stores/settings';
import type { ResponseVerbosity } from '@/types/api';

const props = withDefaults(
  defineProps<{
    modelValue: ResponseVerbosity;
    disabled?: boolean;
    compact?: boolean;
    composer?: boolean;
    menuSide?: 'top' | 'bottom';
    align?: 'left' | 'right' | 'auto';
    tabindex?: number;
  }>(),
  {
    disabled: false,
    compact: false,
    composer: false,
    menuSide: 'top',
    align: 'left',
    tabindex: 0,
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: ResponseVerbosity];
}>();

const currentOption = computed(
  () =>
    RESPONSE_VERBOSITY_OPTIONS.find((opt) => opt.value === props.modelValue) ??
    RESPONSE_VERBOSITY_OPTIONS[1],
);

const autoAlign = ref<'left' | 'right'>('right');
const trigger = ref<HTMLButtonElement | null>(null);

function measureMenu() {
  if (props.align !== 'auto' || !trigger.value) return;
  // 换行后控件可能靠近视口左侧，按菜单实际宽度（w-56）预留空间。
  const menuWidth = 14 * parseFloat(getComputedStyle(document.documentElement).fontSize);
  autoAlign.value = trigger.value.getBoundingClientRect().right < menuWidth ? 'left' : 'right';
}

function selectOption(value: ResponseVerbosity, close: () => void) {
  emit('update:modelValue', value);
  close();
}
</script>

<template>
  <DropdownMenu
    :side="menuSide"
    :align="align === 'auto' ? autoAlign : align"
    :disabled="disabled"
    wrapper-class="inline-block"
    class="w-56"
    @opening="measureMenu"
  >
    <template #trigger="{ open }">
      <button
        ref="trigger"
        type="button"
        data-testid="verbosity-picker-trigger"
        :disabled="disabled"
        :tabindex="tabindex"
        :aria-label="`回答详略度：${currentOption.label}`"
        :aria-expanded="open"
        aria-haspopup="menu"
        :title="`回答详略度：${currentOption.label}`"
        class="inline-flex h-7 cursor-pointer items-center justify-between gap-1.5 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-xs transition-colors hover:bg-[var(--bg-subtle)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-45"
        :class="
          composer
            ? 'text-[var(--composer-picker-text)]'
            : 'font-medium text-[var(--text-primary)] hover:border-[var(--accent-primary)]/60'
        "
      >
        <span class="inline-flex min-w-0 items-center gap-1">
          <SlidersHorizontal
            v-if="!composer"
            :size="12"
            :stroke-width="1.75"
            class="shrink-0 text-[var(--text-muted)]"
          />
          <span v-if="!compact" class="text-[var(--text-secondary)]">详略 ·</span>
          <span class="truncate">{{ currentOption.label }}</span>
        </span>
        <ChevronDown
          :size="12"
          :stroke-width="1.75"
          class="shrink-0 text-[var(--text-muted)] transition-transform duration-150"
          :class="open ? 'rotate-180' : ''"
        />
      </button>
    </template>

    <template #default="{ close }">
      <div class="space-y-0.5 py-0.5">
        <button
          v-for="opt in RESPONSE_VERBOSITY_OPTIONS"
          :key="opt.value"
          type="button"
          role="menuitem"
          :data-testid="`verbosity-option-${opt.value}`"
          class="flex w-full items-start justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left transition-colors"
          :class="
            modelValue === opt.value
              ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
              : 'text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]'
          "
          @click="selectOption(opt.value, close)"
        >
          <span class="min-w-0 flex-1">
            <span class="block text-xs font-medium">{{ opt.label }}</span>
            <span class="block text-[10px] leading-snug text-[var(--text-muted)]">
              {{ opt.description }}
            </span>
          </span>
          <Check
            v-if="modelValue === opt.value"
            :size="13"
            :stroke-width="2"
            class="mt-0.5 shrink-0"
          />
        </button>
      </div>
    </template>
  </DropdownMenu>
</template>
