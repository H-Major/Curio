import { shallowRef, watchEffect } from 'vue';
import { RemoteError, version } from './protocol';

export interface UpgradeReason {
  relay: string;
  incompatible: boolean;
  cancel?: () => void;
  resolved?: () => boolean;
}
export function newerRelay(remote: unknown, local = version.app_version): remote is string {
  const parse = (v: unknown) =>
    typeof v === 'string' && /^v?\d{1,9}\.\d{1,9}\.\d{1,9}$/.test(v)
      ? v.replace(/^v/, '').split('.').map(Number)
      : undefined;
  const a = parse(remote),
    b = parse(local);
  if (!a || !b) return false;
  return (a.map((n, i) => n - b[i]!).find((n) => n !== 0) ?? 0) > 0;
}

export function possibleMismatch(error: unknown) {
  if (!(error instanceof RemoteError)) return true;
  if ([401, 403, 429].includes(error.status)) return false;
  return (
    ['WIRE_INCOMPATIBLE', 'PROJECTION_INCOMPATIBLE', 'SIGNAL_UNAVAILABLE'].includes(error.code) ||
    (!error.code && (error.status >= 500 || [404, 405, 426].includes(error.status)))
  );
}

export function useRelayUpgrade(
  read: () => Promise<{ version?: { app_version?: string } }>,
  local: () => void,
) {
  const request = shallowRef<UpgradeReason>();
  watchEffect(() => {
    if (request.value?.resolved?.()) request.value = undefined;
  });
  async function lookup() {
    try {
      return (await read()).version?.app_version;
    } catch {
      return undefined;
    }
  }
  function suggest(
    relay: unknown,
    incompatible = false,
    cancel?: () => void,
    resolved?: () => boolean,
  ) {
    if (!request.value && newerRelay(relay) && !resolved?.())
      request.value = { relay, incompatible, cancel, resolved };
  }
  return { request, lookup, suggest, local };
}
