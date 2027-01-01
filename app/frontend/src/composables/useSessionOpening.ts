import { pointCount, sameSpans, shift, type PathSpan } from '@/lib/pathSpans';
import { getActivePinia } from 'pinia';
import { recoverRead } from '@/lib/readRecovery';
import { computed, ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { CHATS } from '@/engine/catalog';
import { useProjectStore } from '@/stores/project';
import { useTreeStore } from '@/stores/tree';
import type { BranchDetail, ResponseVerbosity } from '@/types/api';
import { pushToast } from '@/lib/toast';
import type { QuestionDraftSlot } from '@/lib/attachmentHelpers';
import type { useQuestionDraftSync } from './useQuestionDraftSync';

interface HomeChoice {
  harnessId: string;
  model: string | null;
  effort: string | null;
}

export interface HomeDraft {
  text: string;
  path_spans?: PathSpan[];
  choice?: HomeChoice;
  verbosity?: ResponseVerbosity;
}

interface HomeAction {
  source?: string;
  references?: import('@/types/api').SessionCandidate[];
  choice: HomeChoice;
  verbosity: ResponseVerbosity;
  files?: readonly File[];
}

export interface OpeningSession {
  library: string;
  project: string;
  requestedHarnessId?: string | null;
  state: 'opening' | 'opened' | 'checking' | 'merge' | 'appending' | 'failed' | 'invalid';
  tree?: string;
  reused?: boolean;
  branch?: string;
  text: string;
  path_spans?: PathSpan[];
  selection?: [number, number];
  focused?: boolean;
  composing: boolean;
  action?: HomeAction;
  error?: string;
  append?: { id: string; revision: number; question: string; spans: PathSpan[] };
}

type DraftSync = ReturnType<typeof useQuestionDraftSync>;

// Pre-binding text never enters the real draft or a URL until the tree, root
// and draft have all been verified for the original library and project.
export function useSessionOpening(
  sync: DraftSync,
  read: (id: string, options: { setCurrent: false }) => Promise<BranchDetail>,
  slotFor: (id: string) => QuestionDraftSlot,
  setText: (id: string, text: string, spans?: PathSpan[]) => void,
  available: (id: string) => boolean,
  home: {
    prepare: (id: string, choice: HomeChoice) => Promise<void>;
    complete: (id: string, action: HomeAction) => void;
  },
) {
  const pinia=getActivePinia();
  const homeDrafts = ref<Record<string, HomeDraft>>({});
  const sessions = ref<Record<string, OpeningSession>>({});
  const visible = ref('');
  const activeSession = computed<OpeningSession | undefined>(() => sessions.value[visible.value]);
  let visit = 0;

  function retained(item: OpeningSession) {
    return sessions.value[item.project] === item && useProjectStore(pinia).libraryId === item.library;
  }

  function hideSession() {
    visit++;
    const item = activeSession.value;
    visible.value = '';
    if (item) {
      // A later visit may recover the text, never a pending send or upload.
      item.action = undefined;
      item.composing = false;
      if (item.state === 'checking' || item.state === 'merge') item.state = 'opened';
    }
  }
  function forgetSession(project: string) {
    if (project === visible.value) hideSession();
    delete sessions.value[project];
  }
  function removeSessions(ids?: string[]) {
    if (!ids) homeDrafts.value = {};
    for (const item of Object.values(sessions.value)) {
      if (!ids || (item.branch && ids.includes(item.branch))) forgetSession(item.project);
    }
  }
  async function beginSession(
    project: string,
    harness: string | null,
    retry = false,
    action?: HomeAction,
  ) {
    const directory = useProjectStore(pinia);
    if (!directory.libraryId || !directory.hasGroup(project)) return;
    if (action && directory.currentId !== project) return;
    if (visible.value && visible.value !== project) hideSession();
    const prior = sessions.value[project];
    // A new click on the same project also retries a failed opening. A pending
    // home submission still needs the user to resolve the earlier input first.
    if (prior && !retry && (action || prior.state !== 'failed')) {
      if (action) {
        pushToast(project === CHATS ? '请先点击「新聊天」处理上次的输入。' : '请先点击这个项目旁的「＋」处理上次的输入。', { variant: 'warning' });
        return;
      }
      visible.value = project;
      return;
    }
    if (prior && prior.state !== 'failed') return;
    if (!prior) {
      sessions.value[project] = {
        library: directory.libraryId,
        project,
        path_spans: action ? homeDrafts.value[project]?.path_spans : undefined,
        text: action ? (homeDrafts.value[project]?.text ?? '') : '',
        action,
        composing: false,
        state: 'opening',
      };
      if (action) delete homeDrafts.value[project];
    }
    visible.value = project;
    const item = sessions.value[project];
    item.error = undefined;
    if (item.branch) {
      item.state = 'opened';
      return;
    }
    item.state = 'opening';
    item.requestedHarnessId = harness;
    try {
      const {
        tree,
        root_branch: root,
        reused,
      } = await useTreeStore(pinia).openSession(project, harness);
      if (!retained(item)) return;
      if (
        tree.project_id !== project ||
        tree.root_branch_id !== root.id ||
        tree.id !== root.tree_id ||
        root.parent_branch_id
      ) {
        item.state = 'invalid';
        item.action = undefined;
        item.error = '这个对话刚发生变化，请先复制刚才输入的文字。';
        return;
      }
      item.tree = tree.id;
      item.reused = reused;
      item.branch = root.id;
      item.state = 'opened';
    } catch (err) {
      if (!retained(item)) return;
      item.action = undefined;
      item.error = err instanceof Error && err.message ? err.message : '新建对话中断，请重新打开。';
      item.state = 'failed';
    }
  }

  function validRoot(item: OpeningSession, id: string) {
    const directory = useProjectStore(pinia);
    const tree = item.tree && useTreeStore(pinia).summaries[item.tree];
    return (
      retained(item) && directory.currentId === item.project && directory.hasGroup(item.project) &&
      !!tree && tree.project_id === item.project && tree.root_branch_id === id &&
      (item.project !== CHATS || directory.chatDraftId === tree.id) &&
      directory.order[item.project]?.includes(tree.id) && available(id)
    );
  }
  function invalid(item: OpeningSession) {
    item.action = undefined;
    item.state = 'invalid';
    item.error = '这个对话已被使用或发生变化，请先复制刚才输入的文字。';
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
      const branch = await recoverRead(() => read(id, { setCurrent: false }), current);
      if (!current()) return;
      if (branch.id !== id || branch.tree_id !== item.tree || !validRoot(item, id))
        return invalid(item);
      let result = await sync.loadBranchDrafts(id);
      if (current() && result.status === 'stale') result = await sync.loadBranchDrafts(id);
      if (!current()) return;
      if (result.status !== 'ready') throw new Error('草稿状态刷新失败');
      if (item.composing) {
        item.state = 'opened';
        return;
      }
      if (!item.text && !item.action) return finish(item);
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
        slot.question === item.append.question && sameSpans(slot.path_spans, item.append.spans)
      )
        return finish(item);
      if (slot.conflict !== undefined || slot.syncError) {
        throw new Error('原有草稿尚未保存。请先回到原对话处理草稿，再合并刚输入的文字。');
      }
      // A read verified that the previous append did not produce this version.
      // Only a new explicit choice may append to the newly displayed baseline.
      const hadAttempt = !!item.append;
      item.append = undefined;
      const occupied = () =>
        !!slot.question ||
        !!slot.uploads.length ||
        !!slot.focusAttachmentIds.length ||
        slot.hasUnsyncedText ||
        slot.hasUnsyncedFocus;
      let action = item.action;
      // Never apply a home choice to an existing empty root. Preserve both
      // drafts (merge UI below) and require a fresh send on a different target.
      if (
        action &&
        item.reused &&
        (branch.harness_id !== action.choice.harnessId ||
          (branch.next_model ?? null) !== action.choice.model ||
          (branch.next_effort ?? null) !== action.choice.effort)
      ) {
        item.action = action = undefined;
        pushToast('已保留原对话的 Harness 和模型，请确认后再发送或添加附件。', { variant: 'warning' });
        if (!item.text) return finish(item);
      }
      if (action && !occupied()) {
        await home.prepare(id, action.choice);
        if (!current()) return;
        if (!validRoot(item, id)) return invalid(item);
        if (slot !== slotFor(id) || slot.conflict !== undefined || slot.syncError || slot.isStale)
          throw new Error('原有草稿刚有更新，请重新刷新');
      }
      if (occupied() || hadAttempt) {
        item.action = undefined;
        if (action?.files) {
          pushToast('这里已有草稿，请确认后再添加附件。', { variant: 'warning' });
          if (!item.text) return finish(item);
        }
        item.state = 'merge';
        return;
      }
      if (item.text) setText(id, item.text, item.path_spans);
      finish(item);
      if (action) home.complete(id, action);
    } catch (err) {
      if (!current()) return;
      item.action = undefined;
      item.error = err instanceof Error && err.message ? err.message : '草稿读取中断，请重新打开。';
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
        throw new Error('原有草稿刚有更新，请重新刷新');
      const question = original ? original + '\n' + item.text : item.text;
      const spans = [...(slot.path_spans ?? []), ...shift(item.path_spans, original ? pointCount(original) + 1 : 0)];
      item.append = { id: slot.draftId, revision: slot.draftRevision, question, spans };
      const saved = await getApiClient(pinia).patchDraft(slot.draftId, {
        question,
        ...(spans.length && {path_spans: spans}),
      }, slot.draftRevision);
      if (!retained(item)) return;
      if (
        slot !== slotFor(id) ||
        slot.draftRevision > saved.draft_revision ||
        slot.hasUnsyncedText
      ) {
        throw new Error('原有草稿刚有更新，请重新刷新');
      }
      sync.merge(slot, saved, 'replace');
      finish(item);
    } catch {
      if (!retained(item)) return;
      item.state = 'failed';
      item.error = '没能确认是否合并成功，已为你保留刚才输入的文字。';
    } finally {
      if (item.state === 'appending' && retained(item)) item.state = 'opened';
    }
  }
  return {
    homeDrafts,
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
