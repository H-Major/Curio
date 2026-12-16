import { inject, type InjectionKey } from 'vue';
import type { BranchNodeSummary, Project } from '@/types/api';

export interface CatalogActions {
  project: (
    action: 'create' | 'rename' | 'archive' | 'delete' | 'restore' | 'export',
    project?: Project,
  ) => void;
  selectProject: (pid: string) => void;
  move: (node: BranchNodeSummary) => void;
}
export const catalogActionsKey: InjectionKey<CatalogActions> = Symbol('catalog-actions');
export const useCatalogActions = () => inject(catalogActionsKey, null);
