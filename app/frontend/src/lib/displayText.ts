import { inject, type InjectionKey } from 'vue';

// Shared controls retain their original labels outside a localized view.
export const displayTextKey: InjectionKey<(text: string) => string> = Symbol('displayText');

export function useDisplayText() {
  return inject(displayTextKey, (text: string) => text);
}
