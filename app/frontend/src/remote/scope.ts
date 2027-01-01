import { getActivePinia, type Pinia } from 'pinia';
import { ref, type InjectionKey, type Ref } from 'vue';
import type { Authenticated } from '@/types/auth';

// Only the built-in workspace can share the controlling installation's stores.
export const voiceDeviceKey: InjectionKey<Pinia> = Symbol('voice-device');

export interface Activity {
  running?: Record<string, { project_id: string; pending_approval: boolean }>;
  revision: number;
  pending_approval: boolean;
  generating: boolean;
  unread_failed: boolean;
  unread_completed: boolean;
}

export interface MachineEndpoint {
  base: string;
  readonly view: string;
  readonly library: string;
  readonly namespace: readonly (string | null)[];
  readonly session: Authenticated;
  readonly appearance?: AppearanceBus;
  readonly available: Ref<boolean>;
  readonly active: Ref<boolean>;
  readonly activity: Ref<Activity | undefined>;
  renew: () => Promise<void>;
  revoke: () => void;
  changed: () => void;
}

// Use the Pinia that owns the initiating store, even after await or tab switches.
const endpoints = new WeakMap<Pinia, MachineEndpoint>();
const visibility = new WeakMap<Pinia, Ref<boolean>>();
export function attachMachine(pinia: Pinia, endpoint: MachineEndpoint) {
  if (endpoints.has(pinia)) throw new TypeError('目标已绑定');
  endpoints.set(pinia, endpoint);
  visibility.set(pinia, endpoint.active);
}
export function endpointFor(pinia = getActivePinia()) {
  return pinia && endpoints.get(pinia);
}
export function machineActive(pinia = getActivePinia()) {
  if (!pinia) return ref(true);
  let active = visibility.get(pinia);
  if (!active) visibility.set(pinia, (active = ref(true)));
  return active;
}

export function checkedBase(path: string) {
  if (
    !/^\/(?:api\/v1\/remote|relay\/v1(?:\/contexts\/[A-Za-z0-9_-]+)?)\/links\/[A-Za-z0-9_-]+\/api\/v1$/.test(
      path,
    )
  )
    throw new TypeError('无效服务入口');
  return path;
}

type Appearance = Pick<
  import('@/stores/settings').LocalUiPreferences,
  'theme' | 'accentColor' | 'customAccentColor' | 'markdownTheme' | 'fontSize' | 'chatWidth'
>;
export function appearance(value: string | null, store: (value: Appearance) => void) {
  const listeners = new Set<(value: Appearance) => void>();
  return {
    read: () => value,
    subscribe(cb: (value: Appearance) => void) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    set({ theme, accentColor, customAccentColor, markdownTheme, fontSize, chatWidth }: Appearance) {
      const next = { theme, accentColor, customAccentColor, markdownTheme, fontSize, chatWidth };
      value = JSON.stringify(next);
      store(next);
      for (const cb of listeners) cb(next);
    },
  };
}
export type AppearanceBus = ReturnType<typeof appearance>;
export const pageAppearance = new WeakMap<Pinia, AppearanceBus>();
