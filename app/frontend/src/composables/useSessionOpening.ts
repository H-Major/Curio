import { computed, ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { useProjectStore } from '@/stores/project';
import { useTreeStore } from '@/stores/tree';
import type { BranchDetail } from '@/types/api';
import type { QuestionDraftSlot } from '@/lib/attachmentHelpers';
import type { useQuestionDraftSync } from './useQuestionDraftSync';

export interface OpeningSession {
  library: string;
  project: string;
  started: number;
  state: 'opening' | 'opened' | 'checking' | 'merge' | 'appending' | 'failed' | 'invalid';
  tree?: string;
  branch?: string;
  text: string;
  selection?: [number, number];
  composing: boolean;
  error?: string;
  append?: { id: string; revision: number; question: string };
}

type DraftSync = ReturnType<typeof useQuestionDraftSync>;

// Pre-binding text never enters the real draft or a URL until the tree, root
// and draft have all been verified for the original library and project.
export function useSessionOpening(
  sync: DraftSync,
  read: (id: string, options: { setCurrent: false }) => Promise<BranchDetail>,
  slotFor: (id: string) => QuestionDraftSlot,
  setText: (id: string, text: string) => void,
  available: (id: string) => boolean,
) {
  const sessions = ref<Record<string, OpeningSession>>({});
  const visible = ref('');
  const activeSession = computed<OpeningSession | undefined>(() => sessions.value[visible.value]);
  let visit = 0;

  function retained(item: OpeningSession) {
    return sessions.value[item.project] === item && useProjectStore().libraryId === item.library;
  }

  function hideSession() {
    visit++;
    const item = activeSession.value;
    visible.value = '';
    if (item) {
      item.composing = false;
      if (item.state === 'checking' || item.state === 'merge') item.state = 'opened';
    }
  }
  function forgetSession(project: string) {
    if (project === visible.value) hideSession();
    delete sessions.value[project];
  }
  function removeSessions(ids?: string[]) {
    for (const item of Object.values(sessions.value)) {
      if (!ids || (item.branch && ids.includes(item.branch))) forgetSession(item.project);
    }
  }
  async function beginSession(project: string, harness: string, retry = false) {
    const directory = useProjectStore();
    if (!directory.libraryId || directory.currentId !== project || !directory.current) return;
    const prior = sessions.value[project];
    if (prior && !retry) {
      visible.value = project;
      return;
    }
    if (prior && prior.state !== 'failed') return;
    if (!prior) {
      sessions.value[project] = {
        library: directory.libraryId,
        project,
        text: '',
        composing: false,
        state: 'opening',
        started: performance.now(),
      };
    }
    visible.value = project;
    const item = sessions.value[project];
    item.started = performance.now();
    item.error = undefined;
    if (item.branch) {
      item.state = 'opened';
      return;
    }
    item.state = 'opening';
    try {
      const { tree, root_branch: root } = await useTreeStore().openSession(project, harness);
      if (!retained(item)) return;
      if (
        tree.project_id !== project ||
        tree.root_branch_id !== root.id ||
        tree.id !== root.tree_id ||
        root.parent_branch_id
      ) {
        item.state = 'invalid';
        item.error = '原会话已变更，请复制刚才输入的文字。';
        return;
      }
      item.tree = tree.id;
      item.branch = root.id;
      item.state = 'opened';
    } catch (err) {
      if (!retained(item)) return;
      item.error = err instanceof Error ? err.message : '新建会话失败';
      item.state = 'failed';
    }
  }

  function validRoot(item: OpeningSession, id: string) {
    return (
      retained(item) &&
      useProjectStore().currentId === item.project &&
      useTreeStore().summaries[item.tree!]?.project_id === item.project &&
      available(id)
    );
  }
  function invalid(item: OpeningSession) {
    item.state = 'invalid';
    item.error = '这条会话已被使用或变更，请先复制刚才输入的文字。';
  }

  function finish(item: OpeningSession) {
    if (retained(item)) forgetSession(item.project);
  }
  async function checkSession(item: OpeningSession) {
    const id = item.branch;
    if (!id || activeSession.value !== item || item.state !== 'opened' || item.composing) return;
    const token = ++visit;
    const current = () => activeSession.value === item && visit === token && retained(item);
    item.state = 'checking';
    try {
      const branch = await read(id, { setCurrent: false });
      if (!current()) return;
      if (branch.id !== id || branch.tree_id !== item.tree || !validRoot(item, id))
        return invalid(item);
      let result = await sync.loadBranchDrafts(id);
      if (current() && result.status === 'stale') result = await sync.loadBranchDrafts(id);
      if (!current()) return;
      if (result.status !== 'ready') throw new Error('草稿尚未核对成功');
      if (item.composing) {
        item.state = 'opened';
        return;
      }
      if (!item.text) return finish(item);
      let slot = slotFor(id);
      if (
        !slot.draftId &&
        !slot.hasUnsyncedText &&
        !slot.hasUnsyncedFocus &&
        slot.conflict === undefined
      ) {
        await sync.ensureQuestionServerDraft(id);
        if (!current()) return;
        slot = slotFor(id);
      }
      if (item.composing) {
        item.state = 'opened';
        return;
      }
      if (!validRoot(item, id)) return invalid(item);
      if (
        item.append &&
        slot.draftId === item.append.id &&
        slot.draftRevision > item.append.revision &&
        slot.question === item.append.question
      )
        return finish(item);
      if (slot.conflict !== undefined || slot.syncError) {
        throw new Error('原草稿尚未同步。请先返回原会话处理草稿，再核对临时文字。');
      }
      // A read verified that the previous append did not produce this version.
      // Only a new explicit choice may append to the newly displayed baseline.
      const hadAttempt = !!item.append;
      item.append = undefined;
      if (
        slot.question ||
        slot.uploads.length ||
        slot.focusAttachmentIds.length ||
        slot.hasUnsyncedText ||
        slot.hasUnsyncedFocus ||
        hadAttempt
      ) {
        item.state = 'merge';
        return;
      }
      setText(id, item.text);
      finish(item);
    } catch (err) {
      if (!current()) return;
      item.error = err instanceof Error ? err.message : '草稿读取失败';
      item.state = 'failed';
    }
  }

  async function appendSession() {
    const item = activeSession.value;
    const id = item?.branch;
    if (!item || !id || item.state !== 'merge' || !item.text || item.composing) return;
    if (!validRoot(item, id)) return invalid(item);
    const slot = slotFor(id);
    const original = slot.question;
    item.state = 'appending';
    try {
      await sync.flushQuestionDraftSync(id);
      if (activeSession.value !== item) return;
      if (!validRoot(item, id)) return invalid(item);
      if (
        !slot.draftId ||
        slot !== slotFor(id) ||
        slot.question !== original ||
        slot.syncError ||
        slot.hasUnsyncedText ||
        slot.hasUnsyncedFocus
      )
        throw new Error('原稿有变化，请重新核对');
      const question = original ? original + '\n' + item.text : item.text;
      item.append = { id: slot.draftId, revision: slot.draftRevision, question };
      const saved = await getApiClient().patchDraft(slot.draftId, { question }, slot.draftRevision);
      if (!retained(item)) return;
      if (
        slot !== slotFor(id) ||
        slot.draftRevision > saved.draft_revision ||
        slot.hasUnsyncedText
      ) {
        throw new Error('原稿有变化，请重新核对');
      }
      sync.merge(slot, saved, false);
      finish(item);
    } catch {
      if (!retained(item)) return;
      item.state = 'failed';
      item.error = '追加结果待核对，已保留刚才输入的文字。';
    } finally {
      if (item.state === 'appending' && retained(item)) item.state = 'opened';
    }
  }
  return {
    sessions,
    activeSession,
    hideSession,
    forgetSession,
    removeSessions,
    beginSession,
    checkSession,
    appendSession,
  };
}
