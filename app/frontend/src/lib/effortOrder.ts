import type { EffortOption } from '@/types/api';

// Display order only. Providers determine which values exist and their exact spelling.
const effortOrder = [
  'default',
  'adaptive',
  'between_tools',
  'off',
  'none',
  'minimal',
  'low',
  'medium',
  'high',
  'xhigh',
  'max',
  'ultra',
  'persistent',
];
const ranks = new Map(effortOrder.map((value, index) => [value, index]));

function rank(option: EffortOption | string) {
  const value = typeof option === 'string' ? option : option.value;
  return ranks.get(value.toLowerCase()) ?? ranks.size;
}

export function sortEfforts<T extends EffortOption | string>(options: readonly T[]): T[] {
  // Stable sorting keeps unknown values together in their original order at the end.
  return [...options].sort((a, b) => rank(a) - rank(b));
}
