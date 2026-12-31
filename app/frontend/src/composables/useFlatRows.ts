import { computed } from 'vue';
import { useBranchStore, useProjectStore, useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

export function useFlatRows(pid: string, pinia?: import('pinia').Pinia) {
  const projects = useProjectStore(pinia);
  const trees = useTreeStore(pinia);
  const branches = useBranchStore(pinia);
  type Draft = (typeof branches.localChildRows)[number];
  type Row = { key: string; node: BranchNodeSummary } | { key: string; tree: string; draft: Draft };

  return computed(() => {
    const page = projects.flatPages[pid];
    const members = new Set(projects.order[pid]);
    const local = new Map(branches.localChildRows.map((d) => [d.id, d]));
    const rows: Row[] = [];
    for (const row of page?.rows ?? []) {
      const { tree_id: tree, branch_id: id, draft_id: draftId } = row;
      const root = trees.summaries[tree];
      if (!members.has(tree) || root?.project_id !== pid || tree === projects.chatDraftId) continue;
      if (draftId) {
        const draft = local.get(draftId) ?? {
          parentId: id,
          pending: false,
          id: draftId,
          key: draftId,
          active: false,
          hasContent: true,
          error: false,
          hint: root.title,
        };
        local.delete(draftId);
        rows.push({ key: draft.key, tree, draft });
      } else {
        const detail = trees.treeDetailsById[tree];
        const node =
          id === root.root_branch_id
            ? root.root
            : detail && detail.revision >= root.revision
              ? trees.branchesById[id]
              : projects.flatNodes.get(id);
        if (node?.tree_id === tree) rows.push({ key: id, node });
      }
    }

    // Temporary or unsynced child questions have no server rank. Keep them
    // reachable without promoting the parent or duplicating a saved draft.
    const pending: Row[] = [];
    for (const draft of local.values()) {
      if (!draft.active && !draft.error && !draft.pending) continue;
      const tree = trees.getBranchById(draft.parentId)?.tree_id;
      if (tree && members.has(tree) && trees.summaries[tree]?.project_id === pid)
        pending.push({ key: draft.key, tree, draft });
    }
    return { pending, rows, total: page?.total ?? 0 };
  });
}
