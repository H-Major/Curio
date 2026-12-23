import { getApiClient } from './transport';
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
  branch: string;
  branches: string[];
  status: string;
  worktrees: string[];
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
export function browse(path: string, offset = 0, name?: string) {
  return request<DirectoryPage>(name ? 'directories' : 'directories/list', { path, offset, name });
}
export async function bindDirectory(project: Project, path: string | null) {
  const store = useProjectStore();
  const result = await getApiClient().development<{ development: WorkingDirectory | null }>(
    '/projects/' + encodeURIComponent(project.id) + '/working-directory',
    { development_id: project.development?.id ?? null, path },
  );
  const current = store.projects.find((p) => p.id === project.id);
  if (current && current.development?.id === project.development?.id)
    current.development = result.development ?? undefined;
  store.invalidate();
}
export function target(project: Project) {
  return { project_id: project.id, development_id: project.development?.id };
}
export async function files<T>(project: Project, action: string, body: object = {}) {
  const result = await request<T & { error?: string; detail?: string }>('files', {
    ...target(project),
    action,
    ...body,
  });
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
export function problem(e: unknown) {
  return e instanceof Error ? e.message : '操作未完成，请检查工作目录。';
}
