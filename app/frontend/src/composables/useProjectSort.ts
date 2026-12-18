import { ref } from 'vue';
import { useProjectStore } from '@/stores';
import { reorder } from '@/engine/catalog';
import { pushToast } from '@/lib/toast';

export function useProjectSort() {
  const projects = useProjectStore();
  const saving = ref(false);

  async function step(id: string, delta: -1 | 1) {
    if (saving.value) return;
    const ids = projects.projects.map((project) => project.id);
    const next = reorder(ids, id, delta);
    if (next === ids) return;
    saving.value = true;
    try {
      await projects.command({ kind: 'project_order', ids: next });
      await projects.refresh();
    } catch (e) {
      pushToast(e instanceof Error ? e.message : '排序失败', { variant: 'danger' });
    } finally {
      saving.value = false;
    }
  }

  return { step, saving };
}
