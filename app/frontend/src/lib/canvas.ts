// A paint hint only. Actual preferences are always read from the current account.
const key = 'curiotree.lastCanvas';

export function lastCanvas() {
  try {
    const value = localStorage.getItem(key);
    if (value === 'light' || value === 'dark') return value;
  } catch {
    // Browser storage is optional.
  }
  return null;
}

export function rememberCanvas(mode: 'light' | 'dark' | null) {
  try {
    if (mode) localStorage.setItem(key, mode);
    else localStorage.removeItem(key);
  } catch {
    // Continue with the current document's theme.
  }
}
