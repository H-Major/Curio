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

const initialDelay = 400;
const nextDelay = (delay: number) => Math.min(delay * 2, 15_000);

export function readRecovery(read: () => void) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let delay = initialDelay;

  function schedule() {
    if (timer !== undefined) return;
    timer = setTimeout(() => {
      timer = undefined;
      read();
    }, delay);
    delay = nextDelay(delay);
  }

  function reset() {
    clearTimeout(timer);
    timer = undefined;
    delay = initialDelay;
  }

  return { schedule, reset };
}

// 只重做当前目标的只读请求。调用方仍负责丢弃已经返回的过期结果。
export async function recoverRead<T>(read: () => Promise<T>, current: () => boolean): Promise<T> {
  let delay = initialDelay;
  for (;;) {
    try {
      return await read();
    } catch (error) {
      if (!interruptedRead(error) || !current()) throw error;
      await new Promise<void>((resolve) => setTimeout(resolve, delay));
      if (!current()) throw new DOMException('读取已取消', 'AbortError');
      delay = nextDelay(delay);
    }
  }
}
