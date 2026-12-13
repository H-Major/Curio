<script setup lang="ts">
import { AlertTriangle } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';

withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    description: string;
    detail?: string;
    confirmLabel?: string;
    cancelLabel?: string;
    danger?: boolean;
    loading?: boolean;
  }>(),
  {
    detail: '',
    confirmLabel: '确认',
    cancelLabel: '取消',
    danger: true,
    loading: false,
  },
);

const emit = defineEmits<{
  'update:open': [value: boolean];
  confirm: [];
  cancel: [];
}>();

function onCancel() {
  emit('update:open', false);
  emit('cancel');
}
</script>

<template>
  <Dialog
    :open="open"
    :title="title"
    :prevent-close="loading"
    max-width-class="max-w-md"
    @update:open="emit('update:open', $event)"
  >
    <div class="flex items-start gap-3">
      <div
        class="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full"
        :class="
          danger
            ? 'bg-[var(--status-danger-soft)] text-[var(--status-danger)]'
            : 'bg-[var(--status-warning-soft)] text-[var(--status-warning)]'
        "
      >
        <AlertTriangle :size="18" :stroke-width="1.75" />
      </div>
      <div class="min-w-0 flex-1 space-y-2 text-sm leading-relaxed text-[var(--text-primary)]">
        <p>{{ description }}</p>
        <p
          v-if="detail"
          class="rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 text-xs text-[var(--text-secondary)]"
        >
          {{ detail }}
        </p>
      </div>
    </div>

    <template #footer>
      <Button variant="outline" size="sm" :disabled="loading" @click="onCancel">
        {{ cancelLabel }}
      </Button>
      <Button
        :variant="danger ? 'destructive' : 'default'"
        size="sm"
        :disabled="loading"
        @click="emit('confirm')"
      >
        {{ loading ? '处理中…' : confirmLabel }}
      </Button>
    </template>
  </Dialog>
</template>
