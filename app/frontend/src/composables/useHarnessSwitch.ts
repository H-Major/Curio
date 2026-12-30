import { getActivePinia } from 'pinia';
import { ref, type Ref } from 'vue';
import { createIdempotencyKey } from '@/api/idempotency';
import { getApiClient } from '@/api/transport';
import { useCommandRecovery } from '@/lib/commandRecovery';
import { pushToast } from '@/lib/toast';
import { useTreeStore } from '@/stores/tree';
import { useRunStore } from '@/stores/run';
import { useProjectStore } from '@/stores/project';
import type {
  AsyncRequestStatus,
  BranchDetail,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
} from '@/types/api';

// Unlike a manual child draft, the composer has no draft URL after a reload.
const ticketSlot = 'harness-switch';

export async function readPreparation(requestId: string, pinia=getActivePinia()) {
  const state = await getApiClient(pinia).getRequest(requestId);
  if (
    state.request_id !== requestId ||
    !['ready', 'preparing', 'failed'].includes(state.status) ||
    (state.status === 'ready' && !state.branch_id)
  )
    throw new Error('分支状态不完整');
  return state;
}

export function useHarnessSwitch(
  submitting: Ref<Record<string, 'sending' | 'accepted'>>,
  refresh: (id: string) => Promise<unknown>,
  live: () => boolean,
) {
  const pinia=getActivePinia();
  const {pendingCommand,
  readForCommand,
  recoverSubmission,
  recoverStop,
  trackCommand,} = useCommandRecovery(pinia);
  const switching = ref<Record<string, Partial<AsyncRequestStatus>>>({});
  const created = ref<{ parent: string; branchId: string; treeId: string; visit: number }>();
  const visit = ref(0);
  const cancelling = new Set<string>();

  function clear(id: string) {
    if (!switching.value[id]) return;
    delete switching.value[id];
    delete submitting.value[id];
  }

  async function run(
    parent: BranchDetail,
    prepare?: () => Promise<CreateChildBranchRequest>,
    locked?: string,
  ) {
    const id = parent.id;
    if (submitting.value[id] || switching.value[id]) return;
    const ticket = pendingCommand(id, ticketSlot);
    if (!prepare && !ticket && !locked) return;
    const start = visit.value;
    const api = getApiClient(pinia);
    const library = useProjectStore(pinia).libraryId;
    submitting.value[id] = 'sending';
    switching.value[id] = {};
    const state = switching.value[id]!;
    const current = () =>
      live() && switching.value[id] === state && useProjectStore(pinia).libraryId === library;
    let forget: (() => void) | undefined;
    try {
      const body = !ticket && prepare ? await prepare() : undefined;
      if (!current()) return;
      let requestId = locked;
      if (body || ticket) {
        const key = ticket?.key ?? createIdempotencyKey('child');
        const command = {
          operation: 'children' as const,
          branch: id,
          draft: ticketSlot,
          key,
          current,
        };
        const receipt = await recoverSubmission<CreateChildBranchAccepted>({
          ...command,
          submit: body ? () => api.createChildBranch(id, body, key) : undefined,
        });
        if (!current()) return;
        requestId = receipt.request_id;
        forget = trackCommand(command, id, ticketSlot);
      }
      if (!requestId) return;
      while (current()) {
        const result = await readForCommand(() => readPreparation(requestId, pinia), current);
        if (!current()) return;
        Object.assign(state, result);
        if (result.status === 'preparing') {
          await new Promise((resolve) => setTimeout(resolve, 220));
          continue;
        }
        if (result.status === 'failed') {
          if (result.error?.code !== 'SUMMARY_CANCELLED')
            throw new Error(result.error?.message || '分支未创建，已保留输入。');
          return;
        }
        const branchId = result.branch_id!;
        const treeId = parent.tree_id;
        if (result.tree_id !== treeId || !result.run_id) throw new Error('分支归属异常');
        const trees = useTreeStore(pinia);
        const tree = await readForCommand(() => trees.loadTree(treeId, true), current);
        if (!current()) return;
        const child = tree.branches.find((item) => item.id === branchId);
        if (
          !child ||
          child.parent_branch_id !== id ||
          (body && child.harness_id !== body.harness_id)
        )
          throw new Error('新分支已变更，请从侧栏查看。');
        void useRunStore(pinia)
          .registerNewRun(result.run_id)
          .catch(() => {});
        if ((body || ticket) && start === visit.value)
          created.value = { parent: id, branchId, treeId, visit: start };
        return { body, branchId };
      }
    } catch (e) {
      if (current())
        pushToast(e instanceof Error ? e.message : '未能创建分支', { variant: 'danger' });
    } finally {
      if (current()) {
        forget?.();
        clear(id);
        void refresh(id).catch(() => {});
      }
    }
  }

  async function cancelSwitch(id: string) {
    const state = switching.value[id];
    const request = state?.request_id;
    if (!request || cancelling.has(request) || state.can_cancel === false) return;
    cancelling.add(request);
    const current = () => switching.value[id] === state && live();
    try {
      await recoverStop(
        () => getApiClient(pinia).cancelPreparation(request),
        () => readPreparation(request, pinia),
        (r) => r.status === 'preparing' && r.can_cancel !== false,
        current,
      );
    } catch (e) {
      if (current()) pushToast(e instanceof Error ? e.message : '取消失败', { variant: 'danger' });
    } finally {
      cancelling.delete(request);
    }
  }

  return { switching, created, visit, run, cancelSwitch, clear };
}
