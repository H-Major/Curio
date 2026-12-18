import { ref } from 'vue';
import { useProjectStore } from '@/stores';
import { reorder } from '@/engine/catalog';
import { pushToast } from '@/lib/toast';

export function useProjectSort() {
  const projects = useProjectStore();
  const marker = ref(''),
    saving = ref(false);
  let drag = '',
    revision = 0,
    items: string[] = [];
  function start(id: string, event?: DragEvent) {
    if (saving.value) return;
    drag = id;
    items = projects.projects.map((x) => x.id);
    revision = projects.revision;
    event?.dataTransfer?.setData('text/plain', id);
  }
  function over(id: string, e: DragEvent) {
    if (!drag || id === drag) return;
    e.preventDefault();
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    marker.value = (e.clientY > rect.top + rect.height / 2 ? 'after' : 'before') + id;
  }
  function clear() {
    marker.value = '';
    drag = '';
  }
  async function drop(id: string, after = marker.value === 'after' + id) {
    const next = reorder(items, drag, id, after);
    clear();
    if (next === items || saving.value) return;
    saving.value = true;
    try {
      await projects.command({ kind: 'project_order', ids: next }, revision);
      await projects.refresh();
    } catch (e) {
      pushToast(e instanceof Error ? e.message : '排序失败', { variant: 'danger' });
    } finally {
      saving.value = false;
    }
  }
  function step(id: string, delta: number) {
    if (saving.value) return;
    start(id);
    void drop(items[items.indexOf(id) + delta], delta > 0);
  }
  function border(id: string) {
    return {
      'border-t-2 border-[var(--accent-primary)]': marker.value === 'before' + id,
      'border-b-2 border-[var(--accent-primary)]': marker.value === 'after' + id,
    };
  }
  return { start, over, drop, clear, step, border };
}
