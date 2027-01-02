import { computed, onScopeDispose, provide, ref, watch, watchEffect } from 'vue';
import { createPinia, disposePinia, getActivePinia, type Pinia } from 'pinia';
import { controlsKey } from '@/remote/controller';
import { deviceDirectory, directorySource, type Machine } from '@/remote/deviceDirectory';
import { useProjectStore, useTreeStore } from '@/stores';
import { setIsolatedTransport, getApiClient, getWsClient } from '@/api/transport';
import { disableDevicePersistence } from '@/lib/devicePreferences';
import { useDisplayText } from '@/lib/displayText';
import { agentChats, type Story } from '@/components/intro/conversation';
import type { DemoState } from './frame';
import { directoryRows } from './fixtures';

const noop = () => {};
function seed(pinia: Pinia, rows: ReturnType<typeof directoryRows>) {
  const projects = useProjectStore(pinia);
  const trees = useTreeStore(pinia);
  projects.projects = rows.map((row) => row.project);
  projects.order.chats = [];
  for (const { project, trees: list } of rows) {
    projects.sidebar.projects[project.id] = { open: list.length > 0, limit: 6 };
    projects.order[project.id] = list.map((t) => t.id);
    for (const tree of list) {
      projects.draftRoots[tree.id] = false;
      trees.summaries[tree.id] = tree;
    }
  }
}

// Supply snapshots of the two directories without registering background sync.
export function provideDemoDirectory(snapshot: () => DemoState, story: Story) {
  const tr = useDisplayText();
  const primary = getActivePinia()!;
  const host = computed(() => {
    const state = snapshot();
    if (state.localOnly) return story.local.host;
    return state.mobile ? (state.scene.filtered ? story.remote.host : '') : state.host;
  });
  const linux = computed(() => {
    const state = snapshot();
    if (state.localOnly) return false;
    if (state.story === 'agents')
      return agentChats[state.scene.agent].project.host === story.remote.host;
    return state.host === undefined ? state.scene.linux : state.host === story.remote.host;
  });
  const current = computed(() => (linux.value ? 'linux' : ''));
  const machines = ref<Machine[]>([
    { id: '', name: story.local.host, light: '已连接' },
    { id: 'linux', name: story.remote.host, light: '已连接' },
  ]);
  const directory = deviceDirectory(
    computed(() => !host.value),
    machines,
    current,
    noop,
    noop,
  );
  // Typing and terminal output don't affect the sidebar.
  const activityKey = computed(() => {
    const { asked, sent, replied, read, done, messageCount } = snapshot().scene;
    return [asked, sent, replied, read, done, messageCount].join();
  });
  const readRows = () => directoryRows(story, snapshot().scene, tr, !!snapshot().firstUse);
  const rows = ref(readRows());
  watch(activityKey, () => (rows.value = readRows()));
  const owners = machines.value.map((machine, i) => {
    const pinia = createPinia();
    disableDevicePersistence(pinia);
    setIsolatedTransport({ api: getApiClient(primary), ws: getWsClient(primary) }, pinia);
    onScopeDispose(() => disposePinia(pinia));
    const source = directorySource(
      {
        pinia,
        admin: ref(true),
        navigation: {
          opening: ref(),
          blocked: ref(false),
          error: ref(''),
          retry: noop,
          cancel: noop,
          go: async () => {},
        },
        actions: { project: noop, move: noop, moveChat: noop },
        createTree: noop,
        select: noop,
        rename: noop,
        remove: noop,
        openChild: noop,
        closeDrawer: noop,
      },
      i,
    );
    watchEffect(() => {
      const selected = rows.value.filter((row) => row.host === machine.name);
      seed(pinia, selected);
      for (const row of selected) source.open.add(row.project.id);
    });
    return { source, machine, key: machine.name };
  });
  directory.owners = computed(() => owners);
  watchEffect(() =>
    seed(
      primary,
      rows.value.filter((row) => !host.value || row.host === host.value),
    ),
  );
  provide(controlsKey, {
    directory,
    name: () => (linux.value ? story.remote.host : story.local.host),
    picker: noop,
  });
  return { linux, current, all: directory.enabled };
}
