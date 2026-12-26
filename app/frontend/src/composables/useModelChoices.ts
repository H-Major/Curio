import { ref } from 'vue';
import type { ModelCapability } from '@/types/api';

// Keep both opaque selectors. Only the server can establish equal authorization.
export function useModelChoices() {
  const expanded = ref<string>();
  function rows(models: ModelCapability[], selected: string | null) {
    const byId = new Map(models.map((m) => [m.id, m]));
    const seen = new Set<string>();
    const result: (ModelCapability & {
      toggle?: () => void;
      expanded?: boolean;
      sourceGroup?: ModelCapability;
    })[] = [];
    for (const model of models) {
      if (seen.has(model.id)) continue;
      const other = model.equivalent_model && byId.get(model.equivalent_model);
      if (!other || other.equivalent_model !== model.id) {
        result.push(model);
        continue;
      }
      seen.add(other.id);
      const [local, saved] = model.native ? [model, other] : [other, model];
      const active = selected === saved.id ? saved : local;
      const open = expanded.value === local.id;
      result.push({
        ...active,
        id: 'sources-' + local.id,
        // Keep the disclosure and both source buttons in one stable connection group.
        sourceGroup: local,
        connection_label: active.native ? '本机' : 'Curio 登录',
        expanded: open,
        toggle: () => { expanded.value = open ? undefined : local.id; },
      });
      if (open) {
        for (const m of [local, saved]) {
          result.push({ ...m, sourceGroup: local, label: m.native ? '本机' : 'Curio 登录' });
        }
      }
    }
    return result;
  }
  return rows;
}
