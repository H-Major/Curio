export const maxPublicDomains = 32;
export const defaultTunnelPort = 8001;

// The standalone Mock simulates remote settings without exposing a real listener.
export function localHttpOnly() {
  return __RUN_MODE__ !== 'mock' && globalThis.location?.protocol === 'http:';
}

// Keep in sync with PublicDomains.validate_domains on the backend.
export function isPublicDomain(name: unknown): name is string {
  if (typeof name !== 'string' || name.length > 253) return false;
  const labels = name.split('.');
  return (
    labels.length >= 2 &&
    !/^(?:localhost|[0-9]+|0x[0-9a-f]*)$/.test(labels.at(-1)!) &&
    labels.every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))
  );
}
