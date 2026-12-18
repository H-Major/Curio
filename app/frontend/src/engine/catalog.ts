export function adjacent(before: string[], current: string, after: string[]) {
  const i = before.indexOf(current);
  return (
    [...before.slice(i + 1), ...before.slice(0, i).reverse()].find((id) => after.includes(id)) ??
    after[0]
  );
}

export function reorder(ids: string[], id: string, delta: -1 | 1) {
  const index = ids.indexOf(id);
  const target = index + delta;
  if (index < 0 || target < 0 || target >= ids.length) return ids;
  const next = [...ids];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}
