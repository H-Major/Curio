import { getActivePinia } from 'pinia';
import { interruptedRead } from '@/lib/readRecovery';
import { getApiClient } from '@/api/transport';
import type { Project, ProjectBinding, TraceFileSummary, WorkingDirectory } from '@/types/api';
import { generateUuid } from '@/lib/utils';
import { useProjectStore } from '@/stores/project';

export interface Entry {
  name: string;
  folder: boolean;
}
export interface Listing {
  entries: Entry[];
  next_offset: number | null;
}
export function directoryKey(path: string) {
  // Only normalize drive paths. A backslash can be part of a Unix filename.
  if (!/^[a-z]:[\\/]/i.test(path)) return path;
  return path.replaceAll('\\', '/').replace(/\/$/, '').toLowerCase();
}
export function childDirectory(parent: string, name: string) {
  const separator = /^[a-z]:\\/i.test(parent) ? '\\' : '/';
  return parent + (parent.endsWith(separator) ? '' : separator) + name;
}
export interface ImportCandidate {
  import_id: string;
  path: string;
  names: Record<string, string>;
  named_by?: string[];
}
interface SessionImportResult {
  imported: string[];
  skipped: string[];
  failed: string[];
}
export interface DirectoryPage extends Listing {
  drives?: string[];
  path: string;
  parent: string;
  environment: string;
}
export interface Source {
  text: string;
  revision: string;
}
export interface WorktreeView {
  path: string;
  branch: string;
  head: string;
  locked?: boolean;
  view_id: string | null;
  included: boolean;
}
export interface Repository {
  revision: string;
  branch: string;
  branches: string[];
  head: string;
  upstream: string;
  ahead: number | null;
  behind: number | null;
  changes: { path: string; original_path: string; xy: string }[];
  worktrees: WorktreeView[];
  truncated: boolean;
}
export interface GitTreeStatus {
  repository: boolean;
  revision: string;
  changes: Repository['changes'];
  ignored: string[];
  truncated: boolean;
}
export interface GitHistory {
  commits: { hash: string; title: string; author: string; date: string }[];
  next_offset: number | null;
}
export interface GitPatch {
  text: string;
  truncated: boolean;
}
export interface Program {
  id: string;
  command: string;
  path: string;
  run_id: string | null;
  exit_code: number | null;
}
export interface Page {
  data: string;
  cursor: number;
  done: boolean;
  lost: boolean;
  exit_code?: number | null;
}
export interface QuestionOption {
  id: string;
  label: string;
  kind?: string | null;
}
export interface Question {
  id: string;
  title: string;
  options: QuestionOption[];
  text: boolean;
  detail?: string | null;
  command?: string | null;
  warning?: string | null;
}
export interface TraceLocation {
  path: string;
  line?: number | null;
}
export interface TraceDiff {
  path: string;
  additions: number;
  deletions: number;
  created?: boolean;
  truncated?: boolean;
  old_text?: string | null;
  new_text?: string | null;
  patch?: string | null;
}
export interface TraceMeta {
  harness: string;
  path: string;
  directory: string;
  model?: string | null;
  duration_ms?: number | null;
}
export interface TraceSummary {
  harness?: string | null;
  directory?: string | null;
  model?: string | null;
  duration_ms?: number | null;
  total_steps: number;
  completed_steps: number;
  failed_steps: number;
  running_steps: number;
  read_count: number;
  edit_count: number;
  execute_count: number;
  other_count: number;
  additions: number;
  deletions: number;
  files: TraceFileSummary[];
  has_thought: boolean;
  plan_total: number;
  plan_completed: number;
  active_label?: string | null;
}
export interface TraceStep {
  id: string;
  kind: string;
  tool?: string;
  title: string;
  subtitle?: string | null;
  status: string;
  locations: TraceLocation[];
  exit_code?: number | null;
  is_daemon?: boolean;
  diffs: TraceDiff[];
  additions: number;
  deletions: number;
  output: string;
  output_truncated?: boolean;
  command?: string | null;
  started_at_ms?: number;
  duration_ms?: number | null;
  seq?: number;
}
export interface TracePlanItem {
  content: string;
  status: string;
  priority?: string | null;
}
export interface TraceNotice {
  id: string;
  level: string;
  code?: string | null;
  text: string;
}
export interface TraceSnapshot {
  meta: TraceMeta;
  summary: TraceSummary;
  steps: TraceStep[];
  plan: TracePlanItem[];
  thought: string;
  thought_truncated?: boolean;
  notices: TraceNotice[];
  expired?: boolean;
}
export interface Events extends Page {
  questions: Question[];
  version?: number;
  snapshot?: TraceSnapshot | null;
}

export function target(project: Project) {
  const directory = project.development;
  return {
    project_id: project.id,
    development_id: directory?.id,
    ...(directory?.view_id && { view_id: directory.view_id }),
  };
}
export function useDevelopment(pinia = getActivePinia()) {
  function request<T>(operation: string, body: object, signal?: AbortSignal) {
    return getApiClient(pinia).development<T>('/development/' + operation, body, signal);
  }
  function importCandidates(signal: AbortSignal) {
    return request<ImportCandidate[]>('directories/imports', {}, signal);
  }
  async function* importSessions(target: ProjectBinding, ids: string[], signal: AbortSignal) {
    for (let i = 0; i < ids.length && !signal.aborted; i += 12) {
      yield await request<SessionImportResult>(
        'sessions/import',
        { ...target, session_ids: ids.slice(i, i + 12) },
        signal,
      );
    }
  }
  function browse(path: string, offset: number, signal: AbortSignal) {
    return request<DirectoryPage>('directories/list', { path, offset }, signal);
  }
  function createFolder(path: string, name: string) {
    return request<DirectoryPage>('directories', { path, name });
  }
  async function bindDirectory(project: Project, path: string | null) {
    const store = useProjectStore(pinia);
    let result: { development: WorkingDirectory | null };
    try {
      result = await getApiClient(pinia).development<typeof result>(
        '/projects/' + encodeURIComponent(project.id) + '/working-directory',
        { development_id: project.development?.id ?? null, path },
      );
    } catch (e) {
      if (!interruptedRead(e)) throw e;
      store.invalidate();
      await store.refresh();
      const refreshed = store.projects.find((p) => p.id === project.id);
      if (refreshed && (refreshed.development?.path ?? null) === path) return;
      throw e;
    }
    const current = store.projects.find((p) => p.id === project.id);
    if (current && current.development?.id === project.development?.id)
      current.development = result.development ?? undefined;
    store.invalidate();
  }
  async function files<T>(
    project: Project,
    action:
      | 'list'
      | 'read'
      | 'status'
      | 'tree_status'
      | 'diff'
      | 'history'
      | 'save'
      | 'switch'
      | 'worktrees'
      | 'worktree',
    body: object = {},
    signal?: AbortSignal,
  ) {
    const result = await request<T & { error?: string; detail?: string }>(
      'files',
      {
        ...target(project),
        action,
        ...body,
      },
      signal,
    );
    if (result.error) throw new Error(result.detail || '无法读取 Git 仓库。');
    return result;
  }
  function start(project: Project, command = '') {
    return request<Program>('terminals', {
      ...target(project),
      action: 'start',
      key: generateUuid(),
      command,
    });
  }
  function io(id: string, action: string, params: object = {}, signal?: AbortSignal) {
    return request<Page>(
      'terminals/' + encodeURIComponent(id) + '/io',
      { action, ...params },
      signal,
    );
  }

  return {
    request,
    importCandidates,
    importSessions,
    browse,
    createFolder,
    bindDirectory,
    files,
    start,
    io,
  };
}
export function bindDirectory(project: Project, path: string | null, pinia = getActivePinia()) {
  return useDevelopment(pinia).bindDirectory(project, path);
}
export interface Notice {
  message: string;
  uncertain: boolean;
}

export function problem(e: unknown, pending = '尚未确认操作结果，请先核对当前状态。'): Notice {
  const uncertain = interruptedRead(e);
  const message = uncertain
    ? pending
    : e instanceof Error
      ? e.message
      : '操作未完成，请检查工作目录。';
  return { message, uncertain };
}
