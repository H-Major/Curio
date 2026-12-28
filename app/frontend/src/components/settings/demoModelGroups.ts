import { modelName } from '@/composables/useModelChoices';
import type { DemoOption } from '@/types/auth';

// Demo grants are independent. Keep every option, including unavailable saved grants.
export function demoModelGroups(items: DemoOption[]) {
  const groups = new Map<
    string,
    {
      name: string;
      tags: DemoOption['source_tags'];
      items: { option: DemoOption; name: string }[];
    }
  >();
  for (const option of items) {
    const { connection_label, provider, source_tags } = option;
    const key = JSON.stringify([connection_label, provider, source_tags]);
    let group = groups.get(key);
    if (!group) {
      const name = [connection_label, provider !== connection_label && provider]
        .filter(Boolean)
        .join(' · ');
      group = { name, tags: source_tags, items: [] };
      groups.set(key, group);
    }
    const label = modelName({ label: option.model_label, connection_label });
    group.items.push({ option, name: label });
  }
  for (const group of groups.values()) {
    const seen = new Set<string>();
    const duplicates = new Set<string>();
    for (const { name } of group.items) {
      if (seen.has(name)) duplicates.add(name);
      seen.add(name);
    }
    for (const item of group.items) {
      if (duplicates.has(item.name)) item.name += ' · ' + item.option.option_id.slice(-6);
    }
  }
  return groups;
}
