import { reactive } from 'vue';
import { generateUuid } from './utils';

export type ToastVariant = 'info' | 'success' | 'warning' | 'danger';

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  variant: ToastVariant;
}

const state = reactive<{ items: ToastItem[] }>({
  items: [],
});

export function useToasts() {
  return state;
}

export function pushToast(
  title: string,
  options: { description?: string; variant?: ToastVariant; durationMs?: number } = {},
): string {
  const id = generateUuid();
  const item: ToastItem = {
    id,
    title,
    description: options.description,
    variant: options.variant ?? 'info',
  };
  state.items.push(item);
  const duration = options.durationMs ?? (item.variant === 'danger' ? 5000 : 3200);
  if (duration > 0) {
    setTimeout(() => {
      dismissToast(id);
    }, duration);
  }
  return id;
}

export function dismissToast(id: string): void {
  const idx = state.items.findIndex((t) => t.id === id);
  if (idx >= 0) {
    state.items.splice(idx, 1);
  }
}
