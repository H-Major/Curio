export const maxPublicDomains = 32;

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
