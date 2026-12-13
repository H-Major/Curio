import { generateUuid } from '@/lib/utils';

export function createIdempotencyKey(prefix = 'ct'): string {
  return `${prefix}_${generateUuid()}`;
}
