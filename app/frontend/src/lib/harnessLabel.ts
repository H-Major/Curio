import { useSettingsStore } from '@/stores/settings';
import forms from './harnessIndex.json';
import { historicalModel } from './opencode';
import { isAdapter } from './personal';

export function harnessLabel(id: string): string {
  if (!id) return '请选择 Harness';
  const registered = useSettingsStore().registered.get(id);
  return registered?.display_name ?? (isAdapter(id) ? forms[id].display_name : '原 Harness');
}

export function historicalModelLabel(harness: string | null | undefined, model: string): string {
  if (harness && !isAdapter(harness) && !useSettingsStore().registered.has(harness)) {
    return '原模型';
  }
  return historicalModel(model);
}

export function harnessIconKey(id: string): string {
  return useSettingsStore().registered.get(id)?.icon_key ?? id;
}
