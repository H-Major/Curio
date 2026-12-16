import { ref } from 'vue';
import { useProjectStore, useTreeStore } from '@/stores';
import { reorder } from '@/engine/catalog';
import { pushToast } from '@/lib/toast';
export function useSort(group: 'projects' | 'trees') {
  const projects = useProjectStore(),
    trees = useTreeStore();
  const marker = ref(''),
    saving = ref(false);
  let drag = '',
    revision = 0,
    pid = '',
    items: string[] = [];
  const rows = () => (group === 'projects' ? projects.projects : trees.trees);
  function start(id: string, event?: DragEvent) {
    if (saving.value) return;
    drag = id;
    items = rows().map((x) => x.id);
    revision = projects.revision;
    pid = projects.currentId;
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
      await projects.command(
        group === 'projects'
          ? { kind: 'project_order', ids: next }
          : { kind: 'tree_order', id: pid, ids: next },
        revision,
      );
      if (group === 'projects') await projects.refresh();
      else await projects.list(pid);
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
