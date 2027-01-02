import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import { useProjectStore } from '@/stores/project';
import { useProjectImportStore } from '@/stores/projectImport';
import { problem, useDevelopment } from '@/lib/development';
import { recoverRead } from '@/lib/readRecovery';
import { pushToast } from '@/lib/toast';
import type { Project } from '@/types/api';

export interface LocalSession {
  session_id: string;
  harness_id: string;
  title: string;
  updated_at: string;
  model: string | null;
  count: number | null;
}
interface SessionIndex {
  sessions: LocalSession[];
  unavailable: string[];
}
export interface PendingProject {
  import_id: string;
  path: string;
  title: string;
  sessionIds: string[];
}
interface Turn {
  question: string;
  answer: string;
  model: string | null;
  created_at: string;
  completed_at: string;
}

export function useSessionImport(
  project: Project | PendingProject,
  open: () => boolean,
  close: () => void,
  confirm: (ids: string[]) => void,
) {
  const projects = useProjectStore();
  const settings = useSettingsStore();
  const library = projects.libraryId;
  const { request, importSessions } = useDevelopment();
  const target =
    'import_id' in project
      ? { import_id: project.import_id }
      : { project_id: project.id, development_id: project.development!.id };
  const lifetime = new AbortController();
  const current = () => !lifetime.signal.aborted && library === projects.libraryId;
  const sessions = ref<LocalSession[]>([]);
  const unavailable = ref<string[]>([]);
  const loading = ref(true);
  const error = ref('');
  const progress = ref('');
  const filter = ref('all');
  const imports = useProjectImportStore();
  const selected = ref(new Set('import_id' in project ? project.sessionIds : []));
  const sources = computed(() => {
    const present = new Set(sessions.value.map((s) => s.harness_id));
    const order = new Set([...settings.registered.keys(), ...present]);
    return [...order].filter((id) => present.has(id));
  });
  const visible = computed(() =>
    sessions.value.filter((s) => filter.value === 'all' || s.harness_id === filter.value),
  );
  const selectedHere = computed(
    () => visible.value.filter((s) => selected.value.has(s.session_id)).length,
  );
  const eligible = computed(() => visible.value.filter((row) => row.count !== 0));
  const all = computed(
    () => !!eligible.value.length && eligible.value.length === selectedHere.value,
  );
  function toggle(id: string) {
    if (selected.value.has(id)) selected.value.delete(id);
    else selected.value.add(id);
  }
  // The index is already ordered by last activity. Keep other tabs' selections.
  function selectRecent(limit: number) {
    const next = new Set(selected.value);
    eligible.value.forEach(({ session_id }, index) => {
      if (index < limit) next.add(session_id);
      else next.delete(session_id);
    });
    selected.value = next;
  }
  function toggleAll() {
    selectRecent(all.value ? 0 : eligible.value.length);
  }
  function reconcile(rows: LocalSession[]) {
    sessions.value = rows;
    const present = new Set(rows.filter((r) => r.count !== 0).map((r) => r.session_id));
    for (const key of selected.value) if (!present.has(key)) selected.value.delete(key);
    if (!sources.value.includes(filter.value)) filter.value = 'all';
  }
  async function load() {
    loading.value = true;
    error.value = '';
    try {
      const page = await recoverRead(
        () => request<SessionIndex>('sessions/list', target, lifetime.signal),
        current,
      );
      if (!current()) return;
      unavailable.value = page.unavailable;
      if (target.development_id) {
        const remaining = imports.resume(target.development_id);
        if (remaining) selected.value = remaining;
      }
      reconcile(page.sessions);
    } catch (e) {
      if (current()) error.value = problem(e).message;
    } finally {
      loading.value = false;
    }
  }
  const preview = ref<LocalSession>();
  const turns = ref<Turn[]>([]);
  const reading = ref(false);
  const readError = ref('');
  let reader: AbortController | undefined;
  function back() {
    reader?.abort();
    reading.value = false;
    preview.value = undefined;
    turns.value = [];
    readError.value = '';
  }
  async function inspect(row: LocalSession) {
    back();
    const controller = (reader = new AbortController());
    const active = () => current() && !controller.signal.aborted;
    preview.value = row;
    reading.value = true;
    try {
      const page = await recoverRead(
        () =>
          request<{ turns: Turn[] }>(
            'sessions/preview',
            { ...target, session_id: row.session_id },
            controller.signal,
          ),
        active,
      );
      if (!active()) return;
      turns.value = page.turns;
      row.count = page.turns.length;
      row.model = page.turns.at(-1)?.model || row.model;
      if (!row.count) {
        selected.value.delete(row.session_id);
        readError.value = '没有可导入的完整问答，原记录可能未完成或已移除。';
      }
    } catch (e) {
      if (active()) readError.value = problem(e).message;
    } finally {
      if (active()) reading.value = false;
    }
  }
  async function submit() {
    if (progress.value || loading.value || reading.value || !current()) return;
    const ids = sessions.value
      .filter((s) => selected.value.has(s.session_id))
      .map((s) => s.session_id);
    if (target.import_id !== undefined) {
      if (!error.value) confirm(ids);
      return;
    }
    if (!ids.length) return;
    back();
    error.value = '';
    let added = 0,
      failed = 0;
    try {
      let processed = 0;
      progress.value = '正在导入 0 / ' + ids.length;
      for await (const result of importSessions(target, ids, lifetime.signal)) {
        if (!current()) return;
        added += result.imported.length;
        failed += result.failed.length;
        const done = new Set([...result.imported, ...result.skipped]);
        processed += done.size + result.failed.length;
        progress.value = '正在导入 ' + processed + ' / ' + ids.length;
        reconcile(sessions.value.filter((s) => !done.has(s.session_id)));
      }
      if (!current()) return;
      if (failed)
        error.value =
          '已导入 ' + added + ' 个会话。' + failed + ' 个会话没有可读的完整问答，已保留选择。';
      else {
        pushToast(added ? '已导入 ' + added + ' 个会话' : '所选会话已导入');
        close();
      }
    } catch (e) {
      if (!current()) return;
      // A batch may have committed individual histories before transport loss.
      const notice = problem(e);
      await load();
      if (!error.value)
        error.value = notice.uncertain ? '已重新核对会话列表，请检查剩余选择。' : notice.message;
    } finally {
      progress.value = '';
      if (current()) {
        projects.invalidate();
        if (error.value && !open()) pushToast(error.value, { variant: 'warning' });
      }
    }
  }
  watch(
    () => projects.libraryId,
    (id) => {
      if (id !== library) close();
    },
  );
  onMounted(load);
  onBeforeUnmount(() => {
    lifetime.abort();
    reader?.abort();
  });
  return {
    sessions,
    unavailable,
    filter,
    sources,
    visible,
    selected,
    selectedHere,
    eligible,
    all,
    toggle,
    toggleAll,
    selectRecent,
    loading,
    load,
    error,
    progress,
    preview,
    inspect,
    turns,
    reading,
    readError,
    back,
    submit,
  };
}
