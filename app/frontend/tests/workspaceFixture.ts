import { workspacePinia } from './workspaceAccount';
import { setActivePinia } from 'pinia';
import { mount, flushPromises } from '@vue/test-utils';
import { createMemoryHistory, createRouter } from 'vue-router';
import { afterEach, beforeEach, vi } from 'vitest';
import App from '@/Workspace.vue';
import BranchWorkspaceView from '@/components/views/BranchWorkspaceView.vue';
import EmptyWorkspaceView from '@/components/views/EmptyWorkspaceView.vue';
import HomeWorkspaceView from '@/components/views/HomeWorkspaceView.vue';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore } from '@/stores';

export function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((accept, fail) => {
    resolve = accept;
    reject = fail;
  });
  return { promise, resolve, reject };
}

export function workspaceFixture(branchSync = true) {
  let mock: MockCurioServer;
  let unmount: (() => void) | undefined;
  const scroll = HTMLElement.prototype.scrollIntoView;
  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(workspacePinia());
    mock = new MockCurioServer({ persist: false, branchSync });
    setTransportForTest(mock);
    await useSettingsStore().init();
    await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
    HTMLElement.prototype.scrollIntoView = vi.fn();
  });
  afterEach(() => {
    unmount?.();
    unmount = undefined;
    useRunStore().disposeWs();
    useProjectStore().dispose();
    useBranchStore().resetAll();
    mock.clearAllTimers();
    setTransportForTest(null);
    vi.useRealTimers();
    vi.restoreAllMocks();
    HTMLElement.prototype.scrollIntoView = scroll;
  });
  return {
    get mock() {
      return mock;
    },
    async open(path = '/trees/tree-recursion/branches/b-root') {
      const router = createRouter({
        history: createMemoryHistory(),
        routes: [
          { name: 'home', path: '/', component: HomeWorkspaceView },
          { name: 'project', path: '/projects/:projectId', component: EmptyWorkspaceView },
          {
            name: 'branch',
            path: '/trees/:treeId/branches/:branchId',
            component: BranchWorkspaceView,
            props: true,
          },
        ],
      });
      await router.push(path);
      const app = mount(App, { attachTo: document.body, global: { plugins: [router] } });
      unmount = () => app.unmount();
      await flushPromises();
      return { app, router, mock };
    },
  };
}
