import { ref } from 'vue';
import { it, expect, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { createRouter, createMemoryHistory } from 'vue-router';
import { workspacePinia } from '../workspaceAccount';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useSettingsStore, useProjectStore, useTreeStore } from '@/stores';
import { controlsKey } from '@/remote/controller';
import { deviceDirectory, type Machine } from '@/remote/deviceDirectory';
import { machineActive } from '@/remote/scope';
import StatusLight from '@/remote/StatusLight.vue';
import Workspace from '@/Workspace.vue';
import { routes } from '@/router/routes';

it('AD-11 connection overrides approvals, unread failures, unread completions and generation', async () => {
  const activity = {
    pending_approval: true,
    unread_failed: true,
    unread_completed: true,
    generating: true,
  };
  const lamp = mount(StatusLight, { props: { activity, state: '正在恢复' } });
  expect(lamp.attributes('data-status-indicator')).toBeUndefined();
  await lamp.setProps({ state: '离线' });
  expect(lamp.attributes('data-color')).toBe('gray');
  await lamp.setProps({ state: '已连接' });
  for (const [key, indicator] of [
    ['pending_approval', 'approval'],
    ['generating', 'running'],
    ['unread_failed', 'danger'],
    ['unread_completed', 'unread'],
  ] as const) {
    expect(lamp.attributes('data-status-indicator')).toBe(indicator);
    activity[key] = false;
    await lamp.setProps({ activity: { ...activity } });
  }
  expect(lamp.attributes('data-color')).toBe('green');
  expect(lamp.attributes('data-status-indicator')).toBeUndefined();
  await lamp.setProps({ state: undefined });
  expect(lamp.find('.device-light').exists()).toBe(false);
  await lamp.setProps({ activity: { generating: true } });
  expect(lamp.attributes('data-status-indicator')).toBe('running');
  await lamp.setProps({ hideGenerating: true });
  expect(lamp.find('.device-light').exists()).toBe(false);
  await lamp.setProps({ activity: { generating: true, unread_completed: true } });
  expect(lamp.attributes('data-status-indicator')).toBe('unread');
  expect(lamp.classes()).toContain('bg-[#3988f5]');
  lamp.unmount();
});

it('AD-02/04/07 two workspaces with matching project and branch IDs keep their own navigation', async () => {
  const current = ref('A');
  const enabled = ref(true);
  const machines = ref<Machine[]>(
    ['A', 'B'].map((id) => ({ id, name: 'Host ' + id, light: '已连接' })),
  );
  const apps = new Map<string, ReturnType<typeof workspacePinia>>();
  const choose = vi.fn();
  const directory = deviceDirectory(
    enabled,
    machines,
    current,
    (id) => {
      for (const [key, pinia] of apps) machineActive(pinia).value = key === id;
      current.value = id;
    },
    choose,
  );
  const previous = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  const cleanup: Array<() => void> = [];
  async function attach(id: string) {
    const pinia = workspacePinia();
    apps.set(id, pinia);
    machineActive(pinia).value = id === current.value;
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock, pinia);
    const settings = useSettingsStore(pinia);
    await settings.init();
    await settings.confirmChoice('codex', 'gpt-6-luna', 'low');
    if (id === 'B') {
      // The server knows this selector before the inactive workspace loads its catalog.
      const selector = 'codex:remote:gpt-6-luna';
      mock.state.capabilities.models.push({
        ...mock.state.capabilities.models[0]!,
        id: selector,
        native_id: 'gpt-6-luna',
      });
      for (const branch of Object.values(mock.state.branches)) {
        branch.harness_id = 'codex';
        branch.next_model = selector;
      }
    }
    const projects = useProjectStore(pinia);
    await projects.refresh();
    for (let i = 0; i < (id === 'B' ? 11 : 1); i++) {
      const { root_branch: root } = await useTreeStore(pinia).openSession('chats', 'codex');
      await mock.api.submitQuestion(
        root.id,
        {
          harness_id: 'codex',
          question: id + ' 聊天 ' + i,
          tip_version_id: null,
          model: 'gpt-6-luna',
          effort: 'low',
        },
        id + '-seed-' + i,
      );
      await projects.refresh();
    }
    const router = createRouter({ history: createMemoryHistory(), routes });
    await router.push('/app');
    const app = mount(Workspace, {
      attachTo: document.body,
      global: {
        plugins: [pinia, router],
        provide: {
          [controlsKey as symbol]: {
            machineId: id,
            directory,
            name: () => 'Host ' + id,
            picker: vi.fn(),
          },
        },
      },
    });
    cleanup.push(() => {
      app.unmount();
      mock.clearAllTimers();
    });
    await flushPromises();
    return { app, router, projects: useProjectStore(pinia) };
  }
  try {
    const a = await attach('A');
    const b = await attach('B');
    const chats = () => a.app.findAll('[aria-labelledby="chats-heading"] [id^="branch-row-"]');
    await vi.waitFor(() => expect(chats()).toHaveLength(10));
    expect(chats()[0]!.text()).toContain('Host B');
    await a.app.get('[aria-label="展开更多聊天"]').trigger('click');
    await vi.waitFor(() => expect(chats()).toHaveLength(12));
    expect(chats().at(-1)!.text()).toContain('Host A');
    await a.app.get('[aria-label="收起聊天"]').trigger('click');
    expect(chats()).toHaveLength(10);
    const groups = () => a.app.findAll('[data-project-id="default"]');
    expect(groups()).toHaveLength(2);
    b.projects.noteUsage({
      project_id: 'default',
      tree_id: 'tree-recursion',
      item_id: 'b-root',
      used_at: '2099-06-01',
    });
    await flushPromises();
    expect(groups()[0]!.text()).toContain('Host B');
    await a.app.get('#new-chat').trigger('click');
    expect(choose).toHaveBeenCalledWith(expect.anything(), 'chat');
    await a.app.get('[aria-label="新建项目"]').trigger('click');
    expect(choose).toHaveBeenCalledWith(expect.anything(), 'project');
    const group = groups()[0]!;
    const lamp = () => group.get('button[id^="project-"] .device-light');
    const chat = chats()[0]!;
    const chatId = chat.attributes('data-branch-id')!;
    const hostB = machines.value[1]!;
    hostB.activity = {
      revision: 1,
      pending_approval: true,
      generating: true,
      unread_completed: false,
      unread_failed: false,
      running: {
        'b-linear': { project_id: 'default', pending_approval: true },
        'b-root': { project_id: 'default', pending_approval: false },
        [chatId]: { project_id: 'chats', pending_approval: true },
      },
    };
    await flushPromises();
    expect(lamp().attributes('data-status-indicator')).toBe('approval');
    expect(chat.get('[data-status-indicator]').attributes('data-status-indicator')).toBe('approval');
    const pendingChat = hostB.activity.running?.[chatId];
    if (!pendingChat) throw new Error('Expected Host B to have a running chat');
    pendingChat.pending_approval = false;
    await flushPromises();
    expect(
      chat.find('[data-status-indicator="running"], .device-light[data-color]').exists(),
    ).toBe(false);
    await group.get('[aria-expanded=false]').trigger('click');
    await flushPromises();
    expect(current.value).toBe('A');
    const node = group.get('[id^="branch-row-"]');
    const catalog = useSettingsStore(apps.get('B')!).registered.get('codex');
    expect(catalog?.models.some((m) => m.id === 'codex:remote:gpt-6-luna')).toBeFalsy();
    expect(node.get('[data-model-icon]').attributes('data-model-icon')).toBe('chatgpt');
    const id = node.attributes('data-branch-id')!;
    const indicator = (branch: string) =>
      group
        .get(`[data-branch-id="${branch}"] [data-status-indicator]`)
        .attributes('data-status-indicator');
    expect(indicator('b-linear')).toBe('approval');
    expect(lamp().attributes('data-status-indicator')).toBe('running');
    await group.get('[aria-label="展开默认项目的更多会话"]').trigger('click');
    await vi.waitFor(() => expect(group.find('[data-branch-id="b-root"]').exists()).toBe(true));
    expect(
      group.find('[data-branch-id="b-root"] [data-status-indicator="running"]').exists(),
    ).toBe(false);
    expect(lamp().attributes('data-status-indicator')).toBeUndefined();
    await group.get('[aria-label="收起默认项目的会话"]').trigger('click');
    expect(lamp().attributes('data-status-indicator')).toBe('running');
    hostB.light = '离线';
    await flushPromises();
    expect(chat.get('.device-light').attributes('data-color')).toBe('gray');
    await node.trigger('click');
    expect(current.value).toBe('A');
    expect(group.get('[role=status]').text()).toContain('离线');
    hostB.light = '已连接';
    await flushPromises();
    expect(group.find('[role=status]').exists()).toBe(false);
    await node.trigger('click');
    await vi.waitFor(() => expect(b.router.currentRoute.value.params.branchId).toBe(id));
    expect(current.value).toBe('B');
    expect(a.router.currentRoute.value.name).toBe('home');
    expect(enabled.value).toBe(true);
    await vi.waitFor(() =>
      expect(b.app.get('[data-testid="composer-section"]').text()).toContain('Host B'),
    );
    enabled.value = false;
    await flushPromises();
    expect(b.app.get('[data-testid="composer-section"]').text()).not.toContain('Host B');
  } finally {
    cleanup.forEach((fn) => fn());
    HTMLElement.prototype.scrollIntoView = previous;
    localStorage.clear();
  }
});
