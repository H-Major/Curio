import { inject, provide, reactive, shallowReactive, toRefs, watch, type InjectionKey } from 'vue';
import type { Notice, Source } from '@/lib/development';
import type { Project } from '@/types/api';

interface Editor {
  binding: string;
  view: string;
  tab: number;
  scope: string;
  directory: string;
  path: string;
  source: Source | undefined;
  draft: string;
  conflict: Source | undefined;
  saving: boolean;
  error: Notice | undefined;
}

// 同一工作区内，收起侧栏或切换会话后仍能继续编辑。按绑定分开，避免写入新目录。
const key: InjectionKey<Map<string, Editor>> = Symbol('sourceDrafts');
export const bindingKey = (project: Project) =>
  JSON.stringify([project.id, project.development?.id]);
export const editorKey = (project: Project, view = project.development?.view_id) =>
  JSON.stringify([bindingKey(project), view]);
export function hasDrafts(drafts: Map<string, Editor> | null, project: Project) {
  return !!drafts && [...drafts.values()].some((draft) => draft.binding === bindingKey(project));
}
export const useSourceDrafts = () => inject(key, null);

export function provideSourceDrafts(projects: () => Project[]) {
  const drafts = shallowReactive(new Map<string, Editor>());
  provide(key, drafts);
  watch(
    () => drafts.size > 0 && projects().some((project) => hasDrafts(drafts, project)),
    (dirty, _, cleanup) => {
      if (!dirty) return;
      const warn = (event: BeforeUnloadEvent) => {
        event.preventDefault();
        event.returnValue = true;
      };
      window.addEventListener('beforeunload', warn);
      cleanup(() => window.removeEventListener('beforeunload', warn));
    },
  );
  return drafts;
}

export function useSourceEditor(project: Project, tab = 1, scope = '') {
  const drafts = useSourceDrafts();
  const view = editorKey(project);
  const id = JSON.stringify([view, scope, tab]);
  const state =
    drafts?.get(id) ??
    reactive<Editor>({
      binding: bindingKey(project),
      view,
      tab,
      scope,
      directory: project.development?.path ?? '',
      path: '',
      source: undefined,
      draft: '',
      conflict: undefined,
      saving: false,
      error: undefined,
    });
  function remember() {
    if (state.saving || (state.source && state.draft !== state.source.text)) drafts?.set(id, state);
    else if (drafts?.get(id) === state) drafts.delete(id);
  }
  watch(() => [state.source, state.draft, state.saving], remember);
  return { ...toRefs(state), remember };
}
