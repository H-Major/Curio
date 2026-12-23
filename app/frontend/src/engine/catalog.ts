export function adjacent(before: string[], current: string, after: string[]) {
  const i = before.indexOf(current);
  return (
    [...before.slice(i + 1), ...before.slice(0, i).reverse()].find((id) => after.includes(id)) ??
    after[0]
  );
}

export const pageSize = 6;

export interface SidebarList {
  open: boolean;
  limit: number;
}

export function listLimit(count: number) {
  return Math.max(1, Math.ceil(count / pageSize)) * pageSize;
}

export function listState(value: unknown, open = false): SidebarList {
  const saved = value as Partial<SidebarList> | null;
  const limit = saved?.limit;
  return {
    open: typeof saved?.open === 'boolean' ? saved.open : open,
    limit:
      limit && Number.isSafeInteger(limit) && limit > 0 && limit % pageSize === 0
        ? limit
        : pageSize,
  };
}
