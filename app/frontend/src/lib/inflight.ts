// Only share a read until it settles. A newer epoch must never adopt an earlier request.
export function shareReads<T>() {
  const pending = new Map<string, { epoch: string; work: Promise<T> }>();
  return (id: string, epoch: string, read: () => Promise<T>) => {
    const prior = pending.get(id);
    if (prior?.epoch === epoch) return prior.work;
    const work = read().finally(() => {
      if (pending.get(id)?.work === work) pending.delete(id);
    });
    pending.set(id, { epoch, work });
    return work;
  };
}
