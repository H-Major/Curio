import type { AnchorInput } from '@/types/api';
import { useBranchStore } from '@/stores';

export async function openChild(parentId: string, anchor: AnchorInput) {
  const store = useBranchStore();
  const session = await store.resolveChild(parentId, store.stageChild(parentId, anchor));
  if (!session) throw new Error('Missing child session');
  store.activateChild(session);
  return session;
}
