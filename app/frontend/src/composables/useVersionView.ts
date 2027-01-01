import { getActivePinia } from 'pinia';
import { recoverRead } from '@/lib/readRecovery';
import { ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { versionsOf } from '@/engine/branchSync';
import { useProjectStore } from '@/stores/project';
import type {
  AnchorInput,
  AnchorRecord,
  BranchDetail,
  BranchTarget,
  VersionLookupResponse,
} from '@/types/api';
import type { JumpTargetPane } from '@/stores/branch';

interface Options {
  branchId?: string;
  targetPane?: JumpTargetPane;
  current?: () => boolean;
}

export function useVersionView(bindings: {
  current: () => string | null;
  detail: (id: string) => BranchDetail | undefined;
  load: (id: string) => Promise<BranchDetail>;
  locate: (id: string, at: string) => Promise<{ target: BranchTarget | null }>;
  show: (id: string, view: VersionLookupResponse | null, focus?: string) => void;
  highlight: (
    id: string,
    at: string,
    anchor: AnchorInput | AnchorRecord,
    pane: JumpTargetPane,
  ) => void;
  failed: (id: string, error: unknown, targeted: boolean) => void;
}) {
  const pinia=getActivePinia();
  const projects = useProjectStore(pinia);
  const versionRequests = ref<Record<string, { id: string; started: number; failed: boolean }>>({});
  const cache = new Map<string, Map<string, VersionLookupResponse>>();
  const requests = new Map<string, symbol>();

  function cancel(id: string) {
    requests.delete(id);
    delete versionRequests.value[id];
  }
  function clear(id?: string) {
    if (id) {
      cache.delete(id);
      cancel(id);
    } else {
      cache.clear();
      requests.clear();
      versionRequests.value = {};
    }
  }

  function invalidate(id: string) {
    cache.delete(id);
  }

  async function openVersionView(
    versionId: string,
    highlight?: AnchorRecord | AnchorInput,
    options: Options = {},
  ) {
    const id = options.branchId ?? bindings.current();
    if (!id) throw new Error('请先打开对话');
    const seq = Symbol();
    const library = projects.libraryId;
    const sync = projects.branchSync;
    const generation = projects.readGeneration();
    requests.set(id, seq);
    const valid = () =>
      requests.get(id) === seq &&
      library === projects.libraryId &&
      sync === projects.branchSync &&
      generation === projects.readGeneration() &&
      (!options.current || options.current());
    versionRequests.value[id] = { id: versionId, started: performance.now(), failed: false };
    try {
      if (!bindings.detail(id)) await recoverRead(() => bindings.load(id), valid);
      if (!valid()) return;
      let view: VersionLookupResponse | null = null;
      let focus: string | undefined;
      if (sync) {
        const turn = bindings
          .detail(id)
          ?.turns.find(
            (t) =>
              t.question_version_id === versionId || versionsOf(t).some((v) => v.id === versionId),
          );
        let historical = false;
        if (!turn || highlight) {
          const { target } = await recoverRead(() => bindings.locate(id, versionId), valid);
          if (!valid()) return;
          if (!target) throw new Error('找不到要查看的回答版本');
          historical = target.view === 'history';
          focus = target.question_version_id;
        } else {
          historical =
            turn.question_version_id !== versionId && turn.active_answer_version_id !== versionId;
          focus = versionsOf(turn).find((v) => v.id === versionId)?.question_version_id
            ?? turn.question_version_id;
        }
        if (historical) {
          const saved = cache.get(id);
          const revision = bindings.detail(id)?.revision;
          const response =
            saved?.get(versionId) ?? (await recoverRead(() => getApiClient(pinia).getVersion(versionId), valid));
          if (!valid()) return;
          if (
            response.branch_id !== id ||
            response.tree_id !== bindings.detail(id)?.tree_id ||
            response.version.id !== versionId ||
            response.version.branch_id !== id ||
            (response.question_files && response.question_files.question_version_id !== focus)
          ) {
            throw new Error('回答版本加载异常，请重试');
          }
          if (!response.is_historical || revision !== bindings.detail(id)?.revision) {
            const { target } = await recoverRead(() => bindings.locate(id, versionId), valid);
            if (!valid()) return;
            if (target?.view !== 'current') throw new Error('对话内容刚有变动，请重试');
            focus = target.question_version_id;
          } else {
            const entries = cache.get(id) ?? new Map<string, VersionLookupResponse>();
            entries.set(versionId, response);
            cache.set(id, entries);
            view = response;
          }
        }
      } else {
        const response = await recoverRead(() => getApiClient(pinia).getVersion(versionId), valid);
        if (!valid()) return;
        if (response.branch_id !== id || response.version.id !== versionId)
          throw new Error('回答版本加载异常，请重试');
        if (response.is_historical) view = response;
      }
      if (!valid()) return;
      bindings.show(id, view, !view ? focus : undefined);
      if (highlight) bindings.highlight(id, versionId, highlight, options.targetPane ?? 'any');
      return view;
    } catch (error) {
      if (!valid()) return;
      bindings.failed(id, error, true);
      if (valid() && !highlight) versionRequests.value[id].failed = true;
      throw error;
    } finally {
      if (requests.get(id) === seq) {
        requests.delete(id);
        if (!versionRequests.value[id]?.failed) delete versionRequests.value[id];
      }
    }
  }
  function versionBusy(id: string) {
    const state = versionRequests.value[id];
    return !!state && !state.failed;
  }
  function revalidate(id: string, view: VersionLookupResponse) {
    if (!projects.branchSync || versionRequests.value[id] || cache.get(id)?.has(view.version.id))
      return;
    void openVersionView(view.version.id, undefined, { branchId: id }).catch(() => {
      /* retry stays next to the selector */
    });
  }
  return { openVersionView, versionRequests, versionBusy, clear, cancel, invalidate, revalidate };
}
