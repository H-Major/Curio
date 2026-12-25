import { reactive } from 'vue';
import { generateUuid } from './utils';

export type ToastVariant = 'info' | 'neutral' | 'success' | 'warning' | 'danger';

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  variant: ToastVariant;
}

const state = reactive<{ items: ToastItem[] }>({
  items: [],
});

const timers = new Map<string, ReturnType<typeof setTimeout>>();

export function clearToasts() {
  for (const timer of timers.values()) clearTimeout(timer);
  timers.clear();
  state.items.splice(0);
}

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
    timers.set(id, setTimeout(() => dismissToast(id), duration));
  }
  return id;
}

export function dismissToast(id: string): void {
  clearTimeout(timers.get(id));
  timers.delete(id);
  const idx = state.items.findIndex((t) => t.id === id);
  if (idx >= 0) {
    state.items.splice(idx, 1);
  }
}
