import { computed, reactive, ref, watch, type Ref } from 'vue';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { canOpenFileInSidebar } from '@/engine/runDetails';

export type RightTab = 'materials' | 'files' | 'terminal' | 'git';

export interface TabView {
  view: string;
  path?: string;
  tree?: boolean;
  preview?: boolean;
  folders: string[];
  gitScope?: string;
  treesOpen?: boolean;
  folded: string[];
}

export interface SidebarTab {
  id: string;
  kind: RightTab | 'new';
  number: number;
  terminalId?: string;
  views: TabView[];
}

// 命令可能含有凭据，只在本次工作区内随标签保留。
const commands = new WeakMap<SidebarTab, Ref<string>>();
export function terminalCommand(tab: SidebarTab) {
  const command = commands.get(tab) ?? ref('');
  commands.set(tab, command);
  return command;
}

interface SidebarState {
  desktop: boolean;
  mobile: boolean;
  full: boolean;
  worktree?: string;
  opened: SidebarTab[];
  selected: string;
}

const launcher: SidebarTab = { id: 'new', kind: 'new', number: 1, views: [] };
const text = (value: unknown) => (typeof value === 'string' ? value : undefined);
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter(text) : []);

function restore(raw: string | null, desktop: boolean, choices: RightTab[]): SidebarState {
  const empty: SidebarState = { desktop, mobile: false, full: false, opened: [], selected: 'new' };
  if (!raw) return empty;
  try {
    const saved: SidebarState = JSON.parse(raw);
    const opened: SidebarTab[] = [];
    for (const tab of saved.opened) {
      const { kind, number } = tab;
      if (kind === 'new' || !choices.includes(kind)) continue;
      if (!Number.isSafeInteger(number) || number < 1) continue;
      if ((kind === 'materials' || kind === 'git') && number !== 1) continue;
      const id = kind + number;
      if (opened.some((item) => item.id === id)) continue;
      const views = tab.views.map((item) => ({
        view: text(item.view) ?? '',
        path: canOpenFileInSidebar(text(item.path)) ? item.path : undefined,
        tree: item.tree === true,
        preview: item.preview !== false,
        folders: strings(item.folders),
        gitScope: text(item.gitScope),
        treesOpen: item.treesOpen !== false,
        folded: strings(item.folded),
      }));
      opened.push({ id, kind, number, views, terminalId: text(tab.terminalId) });
    }
    return {
      desktop: saved.desktop === true,
      mobile: saved.mobile === true,
      full: saved.full === true,
      worktree: text(saved.worktree),
      opened,
      selected: opened.some((tab) => tab.id === saved.selected) ? saved.selected : 'new',
    };
  } catch {
    return empty;
  }
}

export function tabView(tab: SidebarTab, view = '') {
  const existing = tab.views.find((item) => item.view === view);
  if (existing) return existing;
  const item = reactive<TabView>({ view, folders: [], folded: [] });
  tab.views.push(item);
  return item;
}

export function useSidebarTabs(
  scope: Readonly<Ref<string>>,
  choices: Readonly<Ref<RightTab[]>>,
  defaultOpen = false,
) {
  const device = useDevicePreferences();
  // 仅按会话读取显示位置。设备存储不可用时仍能在当前页面切换和恢复。
  const sessions = new Map<string, SidebarState>();
  const state = computed(() => {
    const key = scope.value;
    let session = sessions.get(key);
    if (!session) {
      session = reactive(restore(device.read(key), defaultOpen, choices.value));
      sessions.set(key, session);
    }
    return session;
  });
  watch(
    scope,
    (key, _, cleanup) => {
      const session = state.value;
      // 同一次操作可能同时修改标签列表和选择。只写一次，始终使用原会话的键。
      let queued = false;
      const stop = watch(
        session,
        () => {
          if (queued) return;
          queued = true;
          queueMicrotask(() => {
            queued = false;
            device.write(key, JSON.stringify(session));
          });
        },
        { flush: 'sync' },
      );
      cleanup(stop);
    },
    { immediate: true, flush: 'sync' },
  );
  const worktree = computed({
    get: () => state.value.worktree,
    set: (id) => {
      state.value.worktree = id;
    },
  });

  const current = computed(
    () => state.value.opened.find((tab) => tab.id === state.value.selected) ?? launcher,
  );
  const list = computed(() =>
    current.value === launcher ? [...state.value.opened, launcher] : state.value.opened,
  );
  function select(id: string) {
    state.value.selected = id;
  }
  function newTab() {
    select(launcher.id);
  }
  // 快捷入口复用当前或已有标签，只有新标签页中的明确选择才多开。
  function open(kind: RightTab, create = false) {
    if (!choices.value.includes(kind)) return;
    const same = state.value.opened.filter((tab) => tab.kind === kind);
    if (same.length && (!create || kind === 'git' || kind === 'materials')) {
      if (current.value.kind !== kind) select(same[0].id);
      return;
    }
    const number = same.reduce((max, tab) => Math.max(max, tab.number), 0) + 1;
    const id = kind + number;
    state.value.opened.push({ id, kind, number, views: [] });
    select(id);
  }
  function close() {
    const { opened, selected } = state.value;
    const index = opened.findIndex((tab) => tab.id === selected);
    if (index !== -1) opened.splice(index, 1);
    select((opened[index] ?? opened.at(-1) ?? launcher).id);
  }
  return { state, choices, worktree, list, current, newTab, select, open, close };
}
