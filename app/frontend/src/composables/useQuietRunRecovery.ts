import { watch } from 'vue';
import { useBranchStore, useRunStore } from '@/stores';

const quietRunDelay = 30_000;

export function useQuietRunRecovery(canRead: () => boolean) {
  const branches = useBranchStore();
  const runs = useRunStore();

  // Separate deadlines keep a streaming pane from masking a stalled neighbour.
  for (const pane of ['currentBranchId', 'secondaryBranchId'] as const) {
    watch(
      () => {
        const id = branches[pane];
        if (
          !id ||
          !canRead() ||
          runs.wsState === 'disconnected' ||
          !branches.isVisiblyViewing(id) ||
          runs.syncingBranches.has(id)
        )
          return null;
        return runs.getActiveRunForBranch(id);
      },
      (run, _, cleanup) => {
        if (!run) return;
        let stopped = false;
        const check = async () => {
          await runs.checkQuietRun(run).catch(() => {});
          if (!stopped) timer = setTimeout(check, quietRunDelay);
        };
        let timer = setTimeout(check, quietRunDelay);
        cleanup(() => {
          stopped = true;
          clearTimeout(timer);
        });
      },
    );
  }
}
