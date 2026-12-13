<script setup lang="ts">
import { computed } from 'vue';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const alertVariants = cva(
  'flex items-start gap-2.5 rounded-[var(--radius-lg)] border px-3.5 py-2.5 text-sm leading-relaxed',
  {
    variants: {
      variant: {
        default: 'bg-[var(--bg-surface)] border-[var(--border-default)] text-[var(--text-primary)]',
        info: 'bg-[var(--accent-primary-soft)] border-[var(--accent-primary)]/30 text-[var(--text-primary)]',
        success: 'bg-[var(--status-success-soft)] border-[var(--status-success)]/35 text-[var(--text-primary)]',
        warning: 'bg-[var(--status-warning-soft)] border-[var(--status-warning)]/40 text-[var(--text-primary)]',
        danger: 'bg-[var(--status-danger-soft)] border-[var(--status-danger)]/40 text-[var(--text-primary)]',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
);

type AlertVariants = VariantProps<typeof alertVariants>;

interface Props {
  variant?: AlertVariants['variant'];
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  variant: 'default',
  class: '',
});

const classes = computed(() => cn(alertVariants({ variant: props.variant }), props.class));
</script>

<template>
  <div role="alert" :class="classes">
    <slot />
  </div>
</template>
