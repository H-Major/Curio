// Only for repeatable reads. A write with no receipt needs reconciliation.
export function interruptedRead(error: unknown): boolean {
  if (error instanceof DOMException && error.name === 'AbortError') return true;
  if (!error || typeof error !== 'object' || !('code' in error)) return false;
  return (
    error.code === 'ACCESS_EXPIRED' ||
    error.code === 'REFRESH_RACE' ||
    error.code === 'NETWORK_ERROR' ||
    error.code === 'SERVICE_UNAVAILABLE'
  );
}

export function readRecovery(read: () => void) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let delay = 400;

  function schedule() {
    if (timer !== undefined) return;
    timer = setTimeout(() => {
      timer = undefined;
      read();
    }, delay);
    delay = Math.min(delay * 2, 15_000);
  }

  function reset() {
    clearTimeout(timer);
    timer = undefined;
    delay = 400;
  }

  return { schedule, reset };
}
