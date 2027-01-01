import type { MessageAnchor } from '@/lib/messagePosition';
import { getActivePinia } from 'pinia';
import { shallowReactive, watch, type Ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { visibleRange } from '@/engine/branchSync';
import { recoverRead } from '@/lib/readRecovery';
import { useProjectStore } from '@/stores/project';
import type { BranchDetail, SwitchTurn } from '@/types/api';

interface History {
  boundary: string;
  items: SwitchTurn[];
  before: boolean;
  after: boolean;
}

export function useSwitchHistory(
  branches: Ref<Record<string, BranchDetail>>,
  denied: (id: string, e: unknown, targeted: boolean) => void,
) {
  const pinia=getActivePinia();
  const history = shallowReactive<Record<string, History>>({});
  const positions = new Map<string, MessageAnchor>();
  const pending = new Map<string, Promise<void>>();
  function clear(id?: string) {
    if (id) {
      delete history[id];
      positions.delete(id);
      pending.delete(id);
    } else {
      for (const key of Object.keys(history)) delete history[key];
      positions.clear();
      pending.clear();
    }
  }

  const project = useProjectStore(pinia);
  watch(
    () => project.libraryId,
    () => clear(),
    { flush: 'sync' },
  );

  function seed(branch: BranchDetail) {
    const source = branch.source;
    const id = branch.id;
    if (source?.origin !== 'harness_switch') {
      if (history[id]) clear(id);
      return;
    }
    const boundary = source.anchor.message_version_id;
    if (history[id]?.boundary === boundary) return;
    const entry: History = { boundary, items: [], before: true, after: false };
    history[id] = entry;
    const parent = branches.value[source.parent_branch_id];
    if (
      !parent ||
      parent.tree_id !== branch.tree_id ||
      parent.harness_id !== source.parent_harness_id
    )
      return;
    const target = parent.turns.find((t) => t.active_answer_version_id === boundary);
    if (!target) return;
    const range = visibleRange(parent, target.question_version_id);
    const items: SwitchTurn[] = [];
    for (const turn of range) {
      const answer = turn.answer_versions.find((a) => a.id === turn.active_answer_version_id);
      if (answer?.status === 'completed') {
        items.push({
          branch_id: parent.id,
          harness_id: parent.harness_id!,
          question_version_id: turn.question_version_id,
          question_message_id: turn.question_message_id,
          question_text: turn.question_text,
          path_spans: turn.path_spans,
          question_created_at: turn.question_created_at,
          question_files: turn.question_files,
          answer: { ...answer, anchors: [] },
          source: null,
        });
      }
      if (turn === target) break;
    }
    if (items.at(-1)?.answer.id !== boundary) return;
    const prior = history[parent.id];
    const first = (range[0]?.position ?? 1) === 1;
    if (first) items[0]!.source = parent.source;
    const older = first && prior && !prior.after ? prior.items : [];
    history[id] = {
      boundary,
      items: [...older, ...items],
      after: false,
      before:
        !first ||
        (parent.source?.origin === 'harness_switch' && (!prior || prior.after || prior.before)),
    };
  }

  function load(
    id: string,
    direction: 'before' | 'after' | 'at' = 'before',
    at?: string,
  ): Promise<void> {
    const existing = pending.get(id);
    if (existing) return existing;
    const page = history[id];
    if (!page) return Promise.resolve();
    const library = project.libraryId;
    const cursor =
      direction === 'at' ? at : page.items.at(direction === 'before' ? 0 : -1)?.question_version_id;
    const current = () => history[id] === page && project.libraryId === library;
    const work = recoverRead(async () => {
      const generation = project.readGeneration();
      const result = await getApiClient(pinia).getSwitchHistory(
        id,
        cursor ? { [direction]: cursor } : {},
      );
      if (
        generation !== project.readGeneration() ||
        result.revision < (branches.value[id]?.revision ?? 0)
      )
        throw new DOMException('历史读取已失效', 'AbortError');
      return result;
    }, current)
      .then((result) => {
        if (!current()) return;
        if (
          result.library_id !== library ||
          result.branch_id !== id ||
          result.items.some(
            (t) => t.answer.branch_id !== t.branch_id || t.answer.status !== 'completed',
          )
        )
          throw new Error('无法核对历史来源');
        const items =
          direction === 'before'
            ? [...result.items, ...page.items]
            : direction === 'after'
              ? [...page.items, ...result.items]
              : result.items;
        if (
          new Set(items.map((t) => t.question_version_id)).size !== items.length ||
          (direction !== 'at' && !result.has_after && items.at(-1)?.answer.id !== page.boundary)
        )
          throw new Error('历史边界已更新');
        history[id] = {
          boundary: page.boundary,
          items,
          before: direction === 'after' ? page.before : result.has_before,
          after: direction === 'before' ? page.after : result.has_after,
        };
      })
      .catch((error) => {
        if (current()) denied(id, error, true);
        throw error;
      })
      .finally(() => {
        if (pending.get(id) === work) pending.delete(id);
      });
    pending.set(id, work);
    return work;
  }
  return { history, load, seed, clear, positions };
}
