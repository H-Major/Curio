import { getActivePinia, type Pinia } from 'pinia';
import {endpointFor} from '@/remote/scope';
import { useAuthStore } from '@/stores/auth';
import type { SessionView } from '@/types/auth';

export const uiKey = 'curio.ui.prefs.v1';
export const sidebarWidthKey = 'curio.sidebar.width';
export const rightSidebarWidthKey = 'curio.sidebar.rightWidth';
export const fileTreeWidthKey = 'curio.development.fileTreeWidth';
export const sidebarCollapsedKey = 'curio.sidebar.collapsed';
export const splitKey = 'curio.dual.splitRatio';
const devices = new WeakMap<ReturnType<typeof useAuthStore>, DevicePreferences>();

export function validId(id: unknown): id is string {
  return typeof id === 'string' && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(id);
}

/** One short-lived binding per mounted account. Refresh keeps the same session ID. */
export function bindDevice(current: () => SessionView | null, scope = '', persist = true) {
  const initial = current();
  let account = initial?.state === 'authenticated' ? { ...initial.user } : null;
  let session = initial?.state === 'authenticated' ? initial.session.id : null;
  let prefix = account ? scope+'curio.account.' + encodeURIComponent(account.id) + '.' : '';
  let retired = false;

  function live() {
    if (retired) return false;
    const now = current();
    // A store may be created during bootstrap. Bind once, on the first
    // authenticated read, and never adopt a replacement account or session.
    if (!account && now?.state === 'authenticated') {
      account = { ...now.user };
      session = now.session.id;
      prefix = scope+'curio.account.' + encodeURIComponent(account.id) + '.';
    }
    return (
      !!account &&
      now?.state === 'authenticated' &&
      now.session.id === session &&
      now.user.id === account.id &&
      now.user.role === account.role
    );
  }
  const scoped = (key: string) => (prefix ? prefix + key.replace(/^curio\./, '') : key);
  function read(key: string) {
    if (!persist || !live()) return null;
    try {
      return localStorage.getItem(scoped(key));
    } catch {
      return null;
    }
  }
  function write(key: string, value: string | null) {
    if (!persist || !live()) return false;
    try {
      if (value == null) localStorage.removeItem(scoped(key));
      else localStorage.setItem(scoped(key), value);
      return read(key) === value;
    } catch {
      return false;
    }
  }
  return {
    live,
    read,
    write,
    preference: read,
    retire() {
      retired = true;
    },
  };
}

export type DevicePreferences = ReturnType<typeof bindDevice>;

// An embedded view may opt out of account storage before constructing any stores.
export function disableDevicePersistence(pinia: Pinia) {
  const auth = useAuthStore(pinia);
  devices.set(auth, bindDevice(() => auth.view, '', false));
}

export function useDevicePreferences(pinia = getActivePinia()): DevicePreferences {
  const auth = useAuthStore(pinia);
  let binding = devices.get(auth);
  if (!binding) {
    const target = endpointFor(pinia);
    binding = bindDevice(() => auth.view,target ? 'curio.machine.'+JSON.stringify(target.namespace)+'.' : '');
    devices.set(auth, binding);
  }
  return binding;
}
