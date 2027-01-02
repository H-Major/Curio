<script setup lang="ts">
import { computed } from 'vue';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap font-medium transition-colors duration-150 select-none cursor-pointer disabled:pointer-events-none disabled:opacity-45 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        default:
          'bg-[var(--control-primary)] text-[var(--control-primary-foreground)] hover:bg-[var(--control-primary-hover)] shadow-xs',
        accent:
          'bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] hover:bg-[var(--accent-primary-hover)] shadow-xs',
        secondary:
          'bg-[var(--bg-subtle)] text-[var(--text-primary)] hover:bg-[var(--border-default)] border border-[var(--border-default)]',
        outline:
          'bg-transparent text-[var(--text-primary)] border border-[var(--border-default)] hover:bg-[var(--bg-subtle)]',
        ghost: 'bg-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]',
        destructive:
          'bg-[var(--status-danger)] text-[var(--status-danger-foreground)] hover:opacity-90',
        destructiveOutline:
          'bg-transparent text-[var(--status-danger)] border border-[var(--status-danger)] hover:bg-[var(--status-danger-soft)]',
        subtle:
          'bg-[var(--control-selected)] text-[var(--text-primary)] hover:bg-[var(--control-selected-hover)]',
      },
      size: {
        xs: 'h-7 px-2 text-xs rounded-[var(--radius-sm)]',
        sm: 'h-8 px-3 text-xs rounded-[var(--radius-md)]',
        md: 'h-9 px-3.5 text-sm rounded-[var(--radius-md)]',
        lg: 'h-10 px-4 text-sm rounded-[var(--radius-md)]',
        icon: 'h-8 w-8 shrink-0 rounded-[var(--radius-md)]',
        workspaceIcon: 'size-9 shrink-0 rounded-[var(--workspace-control-radius)]',
        iconSm: 'h-7 w-7 shrink-0 rounded-[var(--radius-sm)]',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'md',
    },
  },
);

type ButtonVariants = VariantProps<typeof buttonVariants>;

interface Props {
  variant?: ButtonVariants['variant'];
  size?: ButtonVariants['size'];
  type?: 'button' | 'submit' | 'reset';
  disabled?: boolean;
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  variant: 'default',
  size: 'md',
  type: 'button',
  disabled: false,
  class: '',
});

const classes = computed(() =>
  cn(buttonVariants({ variant: props.variant, size: props.size }), props.class),
);
</script>

<template>
  <button :type="type" :disabled="disabled" :class="classes">
    <slot />
  </button>
</template>
