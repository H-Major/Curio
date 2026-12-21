import forms from './harnessIndex.json';
import { isAdapter } from './personal';
import { useSettingsStore } from '@/stores/settings';

export function harnessLabel(id: string): string {
  if (!id) return '请选择 Harness';
  const settings = useSettingsStore();
  if (settings.accountCapabilities) return settings.registered.get(id)?.display_name ?? id;
  // Legacy simulator only.
  if (isAdapter(id)) return forms[id].display_name;
  if (id === 'fake') return 'Fake';
  return id;
}
