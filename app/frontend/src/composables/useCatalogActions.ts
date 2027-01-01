import { inject, type InjectionKey } from 'vue';
import type { ArchivedChat, BranchNodeSummary, Project } from '@/types/api';

export interface CatalogActions {
  project: (
    action:
      | 'create'
      | 'rename'
      | 'archive'
      | 'delete'
      | 'restore'
      | 'export'
      | 'directory'
      | 'tools'
      | 'import-sessions',
    project?: Project,
    event?: MouseEvent,
  ) => void;
  move: (node: BranchNodeSummary) => void;
  moveChat: (chat: ArchivedChat, to: string) => void;
}
export const catalogActionsKey: InjectionKey<CatalogActions> = Symbol('catalog-actions');
export const useCatalogActions = () => inject(catalogActionsKey, null);
