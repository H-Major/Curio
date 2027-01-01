import { useSettingsStore } from '@/stores/settings';

export function useSendShortcut(send: () => void) {
  const settings = useSettingsStore();
  return (event: KeyboardEvent) => {
    if (event.isComposing || event.keyCode === 229 || event.key !== 'Enter') return;
    const modified = event.ctrlKey || event.metaKey;
    const matches =
      settings.localPrefs.sendShortcut === 'enter' ? !event.shiftKey && !modified : modified;
    if (!matches) return;
    event.preventDefault();
    if (!event.repeat) send();
  };
}
