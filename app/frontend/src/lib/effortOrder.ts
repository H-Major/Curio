import type { EffortOption } from '@/types/api';

// Keep native values untouched for selection, persistence and submission.
const effortLabels = new Map([
  ['default', 'Default'],
  ['adaptive', 'Adaptive'],
  ['between_tools', 'Between Tools'],
  ['off', 'Off'],
  ['none', 'None'],
  ['minimal', 'Minimal'],
  ['low', 'Low'],
  ['medium', 'Medium'],
  ['high', 'High'],
  ['xhigh', 'XHigh'],
  ['max', 'Max'],
  ['ultra', 'Ultra'],
  ['persistent', 'Persistent'],
]);
const ranks = new Map([...effortLabels.keys()].map((value, index) => [value, index]));

export function effortLabel(option?: EffortOption | string | null) {
  if (!option) return 'Default';
  const value = typeof option === 'string' ? option : option.value;
  return effortLabels.get(value.toLowerCase()) ?? (typeof option === 'string' ? value : option.label);
}

function rank(option: EffortOption | string) {
  const value = typeof option === 'string' ? option : option.value;
  return ranks.get(value.toLowerCase()) ?? ranks.size;
}

export function sortEfforts<T extends EffortOption | string>(options: readonly T[]): T[] {
  // Stable sorting keeps unknown values together in their original order at the end.
  return [...options].sort((a, b) => rank(a) - rank(b));
}
