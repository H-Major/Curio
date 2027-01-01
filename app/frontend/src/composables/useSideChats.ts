import { onScopeDispose, reactive, watch, type Ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { ApiError } from '@/api/errors';
import { useDevicePreferences, validId } from '@/lib/devicePreferences';
import { recoverRead, interruptedRead } from '@/lib/readRecovery';
import { generateUuid } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useProjectStore, useRunStore } from '@/stores';
import type {
  SideDraft,
  SideFile,
  SideProgress,
  SideQuestion,
  SideQuote,
  SideView,
} from '@/types/sideChat';
import type { SidebarTab, useSidebarTabs } from './useSidebarTabs';

const message = (e: unknown) => (e instanceof Error ? e.message : '侧聊暂时无法使用');
const missing = (e: unknown) => e instanceof ApiError && e.status === 404;
const path = (id: string) => '/side-chats/' + encodeURIComponent(id);

export function useSideChats(
  tabs: ReturnType<typeof useSidebarTabs>,
  open: Readonly<Ref<boolean>>,
  reveal: (show: boolean) => void,
) {
  const branches = useBranchStore();
  const projects = useProjectStore();
  const runs = useRunStore();
  const prefs = useDevicePreferences();
  const api = getApiClient();
  const sessions = new WeakMap<SidebarTab, ReturnType<typeof session>>();
  const removals = new Set<string>();
  let disposed = false;
  const queueKey = (library: string) => 'curio.side.removals.' + library;
  function pending(library: string): string[] {
    try {
      const values: unknown = JSON.parse(prefs.read(queueKey(library)) ?? '[]');
      return Array.isArray(values) ? values.filter(validId) : [];
    } catch {
      return [];
    }
  }
  async function remove(id: string, library: string) {
    if (!validId(id) || removals.has(id) || library !== projects.libraryId) return;
    removals.add(id);
    prefs.write(queueKey(library), JSON.stringify([...new Set([...pending(library), id])]));
    try {
      await recoverRead(
        () => api.sideChat!('DELETE', path(id)),
        () => !disposed && projects.libraryId === library && prefs.live(),
      );
    } catch (e) {
      if (!missing(e)) {
        if (!disposed)
          pushToast('侧聊删除尚未完成', { variant: 'danger', description: message(e) });
        return;
      }
    } finally {
      removals.delete(id);
    }
    prefs.write(queueKey(library), JSON.stringify(pending(library).filter((item) => item !== id)));
  }
  watch(
    () => projects.libraryId,
    (lib) => {
      if (lib) for (const id of pending(lib)) void remove(id, lib);
    },
    { immediate: true },
  );
  onScopeDispose(() => {
    disposed = true;
  });

  function session(tab: SidebarTab) {
    const branch = tab.source!;
    const library = projects.libraryId!;
    const choice = branches.combo(branch);
    const active = runs.getActiveRunForBranch(branch);
    const development = projects.current?.development?.id;
    const draft: SideDraft = {
      harness_id: active?.harness_id ?? choice.harnessId,
      model: active?.model ?? choice.model ?? '',
      effort: active ? active.effort : choice.effort,
      verbosity: branches.getQuestionVerbosity(branch),
      question: '',
      quotes: [],
    };
    const state = reactive({
      draft,
      view: null as SideView | null,
      issue: '',
      closed: false,
      sending: false,
      loading: true,
      uploads: 0,
      focus: 0,
      questions: [] as SideQuestion[],
      scroll: 0,
      follow: true,
    });
    const current = () => !disposed && !state.closed && library === projects.libraryId;
    const url = () => path(tab.sideId!);
    let queue = Promise.resolve();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let dirty = false;
    const copy = () => JSON.parse(JSON.stringify(state.draft)) as SideDraft;
    function perform(action: () => Promise<void>) {
      queue = queue.then(async () => {
        if (!current()) return;
        state.issue = '';
        try {
          await action();
        } catch (e) {
          if (missing(e) && !state.view && tab.sideId && tabs.list.value.includes(tab)) {
            state.closed = true;
            tabs.close(tab.id);
          } else if (current()) state.issue = message(e);
        }
      });
      return queue;
    }
    function load() {
      return perform(async () => {
        state.loading = true;
        try {
          const saved = tab.sideId;
          const result = saved
            ? await recoverRead(() => api.sideChat!<SideView>('GET', path(saved)), current)
            : await api.sideChat!<SideView>(
                'POST',
                '/branches/' + encodeURIComponent(branch) + '/side-chats',
                {},
              );
          if (!current()) {
            if (state.closed && !saved) void remove(result.id, library);
            return;
          }
          if (!saved) tabs.bindSideId(tab, result.id);
          state.view = result;
          if (saved && !dirty) Object.assign(state.draft, result.draft);
        } finally {
          state.loading = false;
        }
      });
    }
    function edit() {
      dirty = true;
      clearTimeout(timer);
      timer = setTimeout(save, 240);
    }
    function save() {
      clearTimeout(timer);
      if (!dirty || state.closed) return;
      void perform(async () => {
        if (!state.view || !dirty) return;
        const draft = copy();
        const revision = state.view.revision;
        // The expected revision makes an uncertain save safe to reconcile.
        const result = await recoverRead(
          async () => {
            try {
              return await api.sideChat!<{ revision: number }>('PATCH', url(), { draft, revision });
            } catch (e) {
              if (!(e instanceof ApiError) || e.code !== 'DRAFT_CONFLICT') throw e;
              const fresh = await api.sideChat!<SideView>('GET', url());
              if (JSON.stringify(fresh.draft) !== JSON.stringify(draft)) throw e;
              return fresh;
            }
          },
          () => current() && !state.sending,
        );
        state.view.revision = result.revision;
        dirty = JSON.stringify(draft) !== JSON.stringify(state.draft);
      });
    }
    function quote(item: SideQuote) {
      void perform(async () => {
        state.draft.quotes.push(item);
        state.focus++;
        edit();
      });
    }
    async function submit() {
      if (state.sending || state.uploads) return;
      state.sending = true;
      clearTimeout(timer);
      try {
        await perform(async () => {
          const view = state.view;
          if (!view || view.turns.at(-1)?.status === 'running') return;
          const draft = copy();
          if (!draft.model || (!draft.question.trim() && !draft.quotes.length)) return;
          const operation = generateUuid();
          const body = {
            draft,
            revision: view.revision,
            operation,
            development_id: development,
            files: view.files.filter((item) => !item.turn_id).map((item) => item.id),
          };
          let result: SideView;
          try {
            result = await api.sideChat!<SideView>('POST', url() + '/turns', body);
          } catch (e) {
            if (!interruptedRead(e) && !(e instanceof ApiError && e.ambiguous)) throw e;
            result = await recoverRead(() => api.sideChat!<SideView>('GET', url()), current);
            if (!result.turns.some((t) => t.operation === operation)) throw e;
          }
          if (!current()) return;
          // Admission returns just this turn. Reconciliation can return the entire page.
          if (result.turns.length === 1 && result.turns[0].operation === operation)
            result.turns = [...view.turns, result.turns[0]];
          state.view = result;
          state.follow = true;
          state.draft.question = '';
          state.draft.quotes = [];
          dirty = false;
          state.focus++;
        });
      } finally {
        state.sending = false;
      }
    }
    async function monitor(turn: string, signal: AbortSignal) {
      const valid = () => current() && !signal.aborted && state.view?.turns.at(-1)?.id === turn;
      let offset = 0,
        after = '';
      try {
        while (valid()) {
          const params = new URLSearchParams({ offset: String(offset), after });
          const data = await recoverRead(
            () =>
              api.sideChat!<SideProgress>(
                'GET',
                url() + '/turns/' + turn + '?' + params,
                undefined,
                signal,
              ),
            valid,
          );
          if (!valid()) return;
          if (data.done) {
            Object.assign(state.view!.turns.at(-1)!, data.turn);
            state.questions = [];
            return;
          }
          const row = state.view!.turns.at(-1)!;
          row.answer = (data.offset ? row.answer : '') + data.text;
          row.steps = data.steps;
          state.questions = data.questions;
          after = data.after;
          offset = data.end;
        }
      } catch (e) {
        if (valid()) state.issue = message(e);
      }
    }
    function control(action: string, body: object = {}) {
      const turn = state.view?.turns.at(-1);
      if (turn?.status === 'running')
        void perform(async () => {
          await api.sideChat!('POST', url() + '/turns/' + turn.id + '/' + action, body);
        });
    }
    function upload(file: File) {
      state.uploads++;
      void perform(async () => {
        if (!state.view) return;
        const base = url() + '/uploads';
        const item = await api.sideChat!<SideFile>('POST', base, {
          name: file.name,
          size_bytes: file.size,
        });
        try {
          await api.sideChat!('PUT', base + '/' + item.id + '/content', file);
          state.view.files.push(item);
        } catch (e) {
          await api.sideChat!('DELETE', base + '/' + item.id).catch(() => {});
          throw e;
        }
      }).finally(() => state.uploads--);
    }
    function detach(file: SideFile) {
      void perform(async () => {
        await api.sideChat!('DELETE', url() + '/uploads/' + file.id);
        if (state.view) state.view.files = state.view.files.filter((item) => item.id !== file.id);
      });
    }
    function close() {
      state.closed = true;
      clearTimeout(timer);
      if (tab.sideId) void remove(tab.sideId, library);
    }
    void load();
    return { state, quote, edit, save, load, submit, monitor, control, upload, detach, close };
  }
  function get(tab: SidebarTab) {
    let chat = sessions.get(tab);
    if (!chat) {
      chat = session(tab);
      sessions.set(tab, chat);
    }
    return chat;
  }
  function start(branch: string, quote?: SideQuote, question = '') {
    const reuse = quote && open.value && tabs.current.value.kind === 'side';
    if (!reuse) {
      tabs.open('side', true);
      if (tabs.current.value.kind !== 'side') return;
      tabs.current.value.source = branch;
      reveal(true);
    }
    const page = get(tabs.current.value);
    if (quote) page.quote(quote);
    if (question) {
      page.state.draft.question = question;
      page.edit();
      void page.submit();
    }
    return true;
  }
  function discard(tab: SidebarTab) {
    const page = sessions.get(tab);
    if (page) page.close();
    else if (tab.sideId && projects.libraryId) void remove(tab.sideId, projects.libraryId);
  }
  return { get, start, discard };
}
