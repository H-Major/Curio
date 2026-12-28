import { ref } from 'vue';
import { sourceNames } from '@/lib/opencode';
import type { ModelCapability } from '@/types/api';

// Some catalogs already include the connection in the label. Keep model qualifiers intact.
export function modelName(model: Pick<ModelCapability, 'label' | 'connection_label' | 'source'>) {
  const alias = model.connection_label;
  const source = model.source && sourceNames[model.source];
  const status = model.label.endsWith('（未确认）') ? '（未确认）' : '';
  const name = model.label.slice(0, model.label.length - status.length);
  const suffixes = [
    ...(alias ? [`（${alias}）`, `(${alias})`, ` · ${alias}`] : []),
    ...(alias && source ? [`（${alias} · ${source}）`] : []),
    ...(source ? [`（${source}）`] : []),
  ];
  const suffix = suffixes.find((s) => name.endsWith(s));
  if (!suffix) return model.label;
  return (name.slice(0, -suffix.length).trimEnd() || name) + status;
}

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
        result.push({ ...model, label: modelName(model) });
        continue;
      }
      seen.add(other.id);
      const [local, saved] = model.native ? [model, other] : [other, model];
      const active = selected === saved.id ? saved : local;
      const open = expanded.value === local.id;
      result.push({
        ...active,
        label: modelName(active),
        id: 'sources-' + local.id,
        // Keep the disclosure and both source buttons in one stable connection group.
        sourceGroup: local,
        connection_label: active.native ? '本机' : 'Curio 登录',
        expanded: open,
        toggle: () => {
          expanded.value = open ? undefined : local.id;
        },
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

// A single provider connection can expose multiple catalogs, e.g. Go and Zen.
export function useModelChoiceGroups() {
  const rows = useModelChoices();
  return (models: ModelCapability[], selected: string | null, fallback: string) => {
    const groups = new Map<string, ReturnType<typeof rows>>();
    const aliases = new Map<string, number>();
    for (const row of rows(models, selected)) {
      const { connection_id, connection_label, source } = row.sourceGroup ?? row;
      const key = JSON.stringify([connection_id || connection_label, source]);
      const items = groups.get(key);
      if (items) items.push(row);
      else {
        groups.set(key, [row]);
        const alias = connection_label || fallback;
        aliases.set(alias, (aliases.get(alias) ?? 0) + 1);
      }
    }

    const labels = new Set<string>();
    return Array.from(groups, ([key, items]) => {
      const connection = items[0].sourceGroup ?? items[0];
      const name = connection.connection_label || fallback;
      const source = connection.source && sourceNames[connection.source];
      const base = source && source !== name && aliases.get(name)! > 1 ? name + ' · ' + source : name;
      let label = base;
      for (let index = 2; labels.has(label); index++) label = base + ' · ' + index;
      labels.add(label);
      return { key, label, items };
    });
  };
}
