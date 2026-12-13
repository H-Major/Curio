<script setup lang="ts">
import { computed } from 'vue';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium leading-tight whitespace-nowrap select-none',
  {
    variants: {
      variant: {
        default: 'bg-[var(--bg-subtle)] text-[var(--text-secondary)] border border-[var(--border-default)]',
        accent: 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]',
        success: 'bg-[var(--status-success-soft)] text-[var(--status-success)]',
        warning: 'bg-[var(--status-warning-soft)] text-[var(--status-warning)]',
        danger: 'bg-[var(--status-danger-soft)] text-[var(--status-danger)]',
        outline: 'bg-transparent text-[var(--text-secondary)] border border-[var(--border-default)]',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
);

type BadgeVariants = VariantProps<typeof badgeVariants>;

interface Props {
  variant?: BadgeVariants['variant'];
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  variant: 'default',
  class: '',
});

const classes = computed(() => cn(badgeVariants({ variant: props.variant }), props.class));
</script>

<template>
  <span :class="classes">
    <slot />
  </span>
</template>
