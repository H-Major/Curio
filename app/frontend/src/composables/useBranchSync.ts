import { useTimelineStore } from '@/stores/timeline';
import { getActivePinia } from 'pinia';
import { ref, watch } from 'vue';
import { ApiError } from '@/api/errors';
import { getApiClient } from '@/api/transport';
import {
  InvalidBranchSync,
  mergeBranch,
  PAGE_SIZE,
  turnCount,
  type Baseline,
  type Direction,
} from '@/engine/branchSync';
import { useProjectStore } from '@/stores/project';
import type { BranchDetail, BranchRead, BranchSyncResponse, BranchTarget } from '@/types/api';

type Result = { detail: BranchDetail; target: BranchTarget | null; draftsEmpty: boolean };
interface Pending {
  key: string;
  started: boolean;
  work: Promise<Result>;
}
interface Channel {
  baseline?: Baseline;
  last?: Pending;
  generation: number;
}
interface PreparedPage {
  base?: string;
  at?: string;
  response: Promise<BranchSyncResponse>;
}

function stale(): never {
  throw new DOMException('对话读取已失效', 'AbortError');
}

/** One serial comparison chain per branch. No request owns a mutable copy of store state. */
export function useBranchSync(bindings: {
  publish: (detail: BranchDetail, reset: boolean) => void;
  failed: (id: string, error: unknown, targeted: boolean) => void;
  clearHistory: (id?: string) => void;
}) {
  const pinia=getActivePinia();
  const projects = useProjectStore(pinia);
  const channels = new Map<string, Channel>();
  const reading = ref<Record<string, string>>({});

  function clear(id?: string) {
    if (id) {
      channels.delete(id);
      delete reading.value[id];
    } else {
      channels.clear();
      reading.value = {};
    }
    bindings.clearHistory(id);
  }
  watch(
    () => [projects.libraryId, projects.branchSync] as const,
    () => clear(),
    { flush: 'sync' },
  );

  function detach(id: string) {
    const channel = channels.get(id);
    if (channel)
      channels.set(id, { baseline: channel.baseline, generation: projects.readGeneration() });
  }

  function anchor(id: string) {
    const detail = channels.get(id)?.baseline?.detail;
    const t = detail?.turns.find((t) => t.question_version_id === reading.value[id]);
    return t?.position && t.position <= turnCount(detail) - PAGE_SIZE
      ? t.question_version_id
      : undefined;
  }

  // Only start transport here. Do not advance the baseline or publish a route
  // until the directory and the requested tree have confirmed membership.
  function prepare(id: string, signal: AbortSignal): PreparedPage | undefined {
    const channel = channels.get(id);
    if (channel?.last) return;
    const base = channel?.baseline?.token;
    const at = anchor(id);
    const intent: BranchRead = at ? { mode: 'locate', at } : { mode: 'tail' };
    const response = getApiClient(pinia).syncBranch(id, intent, base, signal);
    // The user may leave before a consumer exists.
    void response.catch(() => {});
    return { base, at, response };
  }

  function read(
    id: string,
    request: BranchRead,
    options: { boundary?: boolean; replace?: boolean; prepared?: PreparedPage; tree?: string } = {},
  ) {
    const library = projects.libraryId;
    const generation = projects.readGeneration();
    let channel = channels.get(id);
    // A manual retry or connection reset can bypass a hung predecessor. Its
    // confirmed baseline is still valid; its in-flight response is not.
    if (!channel || generation !== channel.generation || options.replace) {
      channel = { generation, baseline: channel?.baseline };
      channels.set(id, channel);
    }
    const owner = channel;
    const key = JSON.stringify([projects.readKey(), request]);
    const last = owner.last;
    if (last?.key === key && (!options.boundary || !last.started)) return last.work;
    const valid = () =>
      channels.get(id) === owner &&
      projects.libraryId === library &&
      projects.branchSync &&
      generation === projects.readGeneration();

    let prepared = options.prepared;
    async function fetchPage(intent: BranchRead, baseline: Baseline | undefined) {
      for (const base of baseline ? [baseline, undefined] : [undefined]) {
        if (!valid()) stale();
        const candidate = prepared;
        prepared = undefined;
        const response = await (candidate && candidate.base === base?.token &&
          (intent.mode === 'tail' ? !candidate.at : intent.mode === 'locate' && intent.at === candidate.at)
          ? candidate.response
          : getApiClient(pinia).syncBranch(id, intent, base?.token));
        if (!valid()) stale();
        try {
          const merged = mergeBranch(base, response, intent, library, id);
          const next =
            response.queue_revision !== undefined &&
            merged.detail.queue_revision !== response.queue_revision
              ? {
                  ...merged,
                  detail: {
                    ...merged.detail,
                    queue_revision: response.queue_revision,
                    has_queue_items: response.has_queue_items,
                  },
                }
              : merged;
          if (options.tree && next.head.tree_id !== options.tree) throw new InvalidBranchSync();
          if (
            baseline &&
            (baseline.head.revision > next.head.revision ||
              baseline.head.tree_id !== next.head.tree_id)
          )
            throw new InvalidBranchSync();
          return {
            next,
            response,
            target: response.target,
            reset: response.kind === 'reset',
            draftsEmpty: response.drafts_empty === true,
          };
        } catch (error) {
          if (!base || !(error instanceof InvalidBranchSync)) throw error;
        }
      }
      throw new InvalidBranchSync();
    }

    async function run(): Promise<Result> {
      pending.started = true;
      if (!valid()) stale();
      const initial = owner.baseline;
      const restore = request.mode === 'tail' ? anchor(id) : undefined;
      const intent: BranchRead = restore ? { mode: 'locate', at: restore } : request;
      let targeted = request.mode !== 'tail';
      try {
        let result;
        try {
          result = await fetchPage(intent, initial);
        } catch (error) {
          if (!valid()) stale();
          if (!(error instanceof ApiError)) throw error;
          // A lost boundary is local to the former path. Verify the branch itself.
          if (
            ((intent.mode === 'before' || intent.mode === 'after') &&
              ['REVISION_CONFLICT', 'NOT_FOUND'].includes(error.code)) ||
            (restore && error.code === 'NOT_FOUND')
          ) {
            targeted = false;
            result = await fetchPage({ mode: 'tail' }, initial);
          } else throw error;
        }
        if (!valid() || owner.baseline !== initial) stale();
        const q = reading.value[id];
        const reset = result.reset;
        // Concurrent appends can push the old reading point outside a rebuilt
        // tail. Locate it at most once, before committing either result.
        if (
          reset &&
          initial &&
          q &&
          initial.rows.has(q) &&
          !result.next.rows.has(q) &&
          intent.mode === 'tail'
        ) {
          try {
            const restored = await fetchPage({ mode: 'locate', at: q }, result.next);
            result = { ...restored, target: result.target };
          } catch (error) {
            if (!(error instanceof ApiError) || error.code !== 'NOT_FOUND') throw error;
          }
        }
        if (!valid() || owner.baseline !== initial) stale();
        const { next, target } = result;
        const timelines = useTimelineStore(pinia);
        timelines.hydrate(result.response.timelines, result.response.timeline_snapshots);
        if (result.response.auto_workspace)
          timelines.workspaces[id] = result.response.auto_workspace;
        else delete timelines.workspaces[id];
        if (q && q === reading.value[id] && !next.rows.has(q)) {
          // Never turn a passive refresh into a switch to a historical path.
          const position = initial?.rows.get(q)?.position;
          const nearby =
            position &&
            next.detail.turns
              .filter((t) => initial?.rows.has(t.question_version_id))
              .sort(
                (a, b) => Math.abs(a.position! - position) - Math.abs(b.position! - position),
              )[0];
          if (nearby) reading.value[id] = nearby.question_version_id;
          else delete reading.value[id];
        }
        if (initial !== next) {
          // Presentation may also contain optimistic edits. Keep it detached.
          bindings.publish(structuredClone(next.detail), reset);
          owner.baseline = next;
        }
        return { detail: next.detail, target, draftsEmpty: result.draftsEmpty };
      } catch (error) {
        if (!valid()) stale();
        bindings.failed(id, error, targeted);
        throw error;
      }
    }
    const pending: Pending = {
      key,
      started: false,
      work: Promise.resolve(last?.work)
        .catch(() => undefined)
        .then(run),
    };
    owner.last = pending;
    const finish = () => {
      if (owner.last === pending) delete owner.last;
    };
    pending.work.then(finish, finish);
    return pending.work;
  }

  function page(id: string, mode: Direction, at: string) {
    return read(id, { mode, at }).then(() => undefined);
  }
  return { read, prepare, clear, detach, reading, page };
}
