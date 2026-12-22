import { useSettingsStore } from '@/stores/settings';

export function harnessLabel(id: string): string {
  if (!id) return '请选择 Harness';
  const settings = useSettingsStore();
  return settings.registered.get(id)?.display_name ?? id;
}

export function harnessIconKey(id: string): string {
  return useSettingsStore().registered.get(id)?.icon_key ?? id;
}
