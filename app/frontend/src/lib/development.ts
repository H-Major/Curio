import { interruptedRead } from '@/lib/readRecovery';
import { getApiClient } from '@/api/transport';
import type { Project, WorkingDirectory } from '@/types/api';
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
export interface DirectoryPage extends Listing {
  path: string;
  parent: string;
  environment: string;
}
export interface Source {
  text: string;
  revision: string;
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
  worktrees: { path: string; branch: string; head: string }[];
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
export interface Question {
  id: string;
  title: string;
  options: { id: string; label: string }[];
  text: boolean;
}
export interface Events extends Page {
  questions: Question[];
}

export function request<T>(operation: string, body: object, signal?: AbortSignal) {
  return getApiClient().development<T>('/development/' + operation, body, signal);
}
export function browse(path: string, offset: number, signal: AbortSignal) {
  return request<DirectoryPage>('directories/list', { path, offset }, signal);
}
export function createFolder(path: string, name: string) {
  return request<DirectoryPage>('directories', { path, name });
}
export async function bindDirectory(project: Project, path: string | null) {
  const store = useProjectStore();
  let result: { development: WorkingDirectory | null };
  try {
    result = await getApiClient().development<typeof result>(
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
export function target(project: Project) {
  return { project_id: project.id, development_id: project.development?.id };
}
export async function files<T>(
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
export function start(project: Project, command = '') {
  return request<Program>('terminals', {
    ...target(project),
    action: 'start',
    key: generateUuid(),
    command,
  });
}
export function io(id: string, action: string, params: object = {}, signal?: AbortSignal) {
  return request<Page>(
    'terminals/' + encodeURIComponent(id) + '/io',
    { action, ...params },
    signal,
  );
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
