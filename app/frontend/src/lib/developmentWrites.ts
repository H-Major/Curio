import { ApiError } from '@/api/errors';

let pending = 0;
let uncertain = false;

// Never retry a mutation to find out whether it succeeded. An ambiguous result
// requires an explicit check by the developer before manually refreshing.
export async function trackWrite<T>(request: Promise<T>): Promise<T> {
  pending++;
  try {
    return await request;
  } catch (error) {
    if (error instanceof ApiError && error.ambiguous) uncertain = true;
    throw error;
  } finally {
    pending--;
  }
}

export function writes() {
  return { pending, uncertain };
}
