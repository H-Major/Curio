import { getActivePinia, type Pinia } from 'pinia';
import { endpointFor } from '@/remote/scope';

export const accessDenied = 'curio:access-denied';
export const libraryChanged = 'curio:library-changed';

const teardown = new WeakMap<Pinia, () => void>();
export function bindTransport(cleanup: () => void, pinia = getActivePinia()) {
  if (pinia) teardown.set(pinia, cleanup);
}

export function revokeWorkspace(
  event: typeof accessDenied | typeof libraryChanged,
  pinia = getActivePinia(),
) {
  if (pinia) {
    teardown.get(pinia)?.();
    teardown.delete(pinia);
    const target = endpointFor(pinia);
    if (target) return event === libraryChanged ? target.changed() : target.revoke();
  }
  window.dispatchEvent(new Event(event));
}

export function reloadLibrary(pinia = getActivePinia()) {
  revokeWorkspace(libraryChanged, pinia);
}
