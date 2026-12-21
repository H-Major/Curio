// The application shell owns navigation. Tear down the active transports
// before notifying views, even when a full reload takes several seconds.
export const accessDenied = 'curio:access-denied';
export const libraryChanged = 'curio:library-changed';

let teardown: (() => void) | undefined;
export function bindTransport(cleanup: () => void) {
  teardown = cleanup;
}

export function revokeWorkspace(event: typeof accessDenied | typeof libraryChanged) {
  teardown?.();
  teardown = undefined;
  window.dispatchEvent(new Event(event));
}

export function reloadLibrary() {
  revokeWorkspace(libraryChanged);
}
