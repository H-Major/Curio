// A remote reload can take seconds. Invalidate the old scope synchronously
// before requesting the next page, including any pending writes and drafts.
export const accessDenied = 'curiotree:access-denied';
export const libraryChanged = 'curiotree:library-changed';

export function reloadLibrary() {
  window.dispatchEvent(new Event(libraryChanged));
  window.location.replace('/');
}
