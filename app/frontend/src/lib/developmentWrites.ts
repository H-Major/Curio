import { ApiError } from '@/api/errors';

let pending = 0;
let uncertain = false;

// Commands keep the reload guard busy during reconciliation in their own stores.
export async function trackWrite<T>(request: Promise<T>, managedCommand = false): Promise<T> {
  pending++;
  try {
    return await request;
  } catch (error) {
    if (!managedCommand && error instanceof ApiError && error.ambiguous) uncertain = true;
    throw error;
  } finally {
    pending--;
  }
}

export function writes() {
  return { pending, uncertain };
}
