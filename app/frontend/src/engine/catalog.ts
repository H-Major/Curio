export function adjacent(before: string[], current: string, after: string[]) {
  const i = before.indexOf(current);
  return (
    [...before.slice(i + 1), ...before.slice(0, i).reverse()].find((id) => after.includes(id)) ??
    after[0]
  );
}

// Reserved directory groups. They never appear among a user's projects.
export const CHATS = 'chats';
export const ARCHIVED_CHATS = 'archived-chats';
export const pageSize = (group?: string) => (group === CHATS ? 10 : 6);

export interface SidebarList {
  open: boolean;
  limit: number;
}

export function listLimit(count: number, group?: string) {
  const size = pageSize(group);
  return Math.max(1, Math.ceil(count / size)) * size;
}

export function listState(value: unknown, open = false, group?: string): SidebarList {
  const saved = value as Partial<SidebarList> | null;
  const limit = saved?.limit;
  const size = pageSize(group);
  return {
    open: group === CHATS || (typeof saved?.open === 'boolean' ? saved.open : open),
    limit: limit && Number.isSafeInteger(limit) && limit > 0 && limit % size === 0 ? limit : size,
  };
}
