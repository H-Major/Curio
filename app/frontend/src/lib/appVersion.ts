export function formatAppVersion(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  return trimmed.startsWith('v') ? trimmed : `v${trimmed}`;
}

export const APP_VERSION = formatAppVersion(__APP_VERSION__);
