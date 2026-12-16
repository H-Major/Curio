export function adjacent(before: string[], current: string, after: string[]) {
  const i = before.indexOf(current);
  return (
    [...before.slice(i + 1), ...before.slice(0, i).reverse()].find((id) => after.includes(id)) ??
    after[0]
  );
}

export function reorder(ids: string[], id: string, at: string, after: boolean) {
  if (!ids.includes(id) || !ids.includes(at) || id === at) return ids;
  const next = ids.filter((x) => x !== id);
  next.splice(next.indexOf(at) + Number(after), 0, id);
  return next;
}
