import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { nextTick } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import CodexConnectionSettings from '@/components/modals/CodexConnectionSettings.vue';
import CodexInstall from '@/components/modals/CodexInstall.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import Composer from '@/components/workspace/Composer.vue';
import * as navigation from '@/composables/useConnectionSettings';
import { useBranchStore, useSettingsStore, useTreeStore } from '@/stores';
import type { CodexState } from '@/types/codex';

describe('Codex 使用已有程序和一键安装', () => {
  let server: MockCurioServer;
  let store: ReturnType<typeof useSettingsStore>;
  let state: CodexState;
  let view: VueWrapper;
  const action = (label: string) => {
    const el = view.findAll('button').find((b) => b.text() === label);
    if (!el) throw new Error('缺少操作 ' + label);
    return el;
  };

  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(createPinia());
    server = new MockCurioServer({ persist: false });
    setTransportForTest({ api: server.api, ws: server.ws });
    Object.assign(server.state.capabilities, {
      connection_status: 'disconnected',
      auth_status: 'unknown',
      default_model: null,
      default_effort: null,
      models: [],
    });
    store = useSettingsStore();
    await store.init();
    state = await server.api.codex({ action: 'status' });
  });

  afterEach(() => {
    view?.unmount();
    useBranchStore().resetAll();
    server.clearAllTimers();
    vi.useRealTimers();
    vi.restoreAllMocks();
    setTransportForTest(null);
  });

  function missing() {
    state.platform = 'wsl2';
    state.program = {
      ...state.program,
      status: 'missing',
      path: null,
      version: null,
      source: null,
    };
    state.installable = true;
  }

  async function show() {
    const calls = vi
      .spyOn(server.api, 'codex')
      .mockImplementation(async () => structuredClone(state));
    view = mount(CodexConnectionSettings);
    await flushPromises();
    return calls;
  }

  it('连接卡片只在有记录时显示检测时间', async () => {
    await show();
    expect(view.text()).not.toContain('检测仅验证程序与连接组件');
    expect(view.text()).toContain('上次连接检测');
    store.capabilities!.checked_at = '';
    await nextTick();
    expect(view.text()).not.toContain('上次连接检测');
    expect(action('重新检测').exists()).toBe(true);
  });

  it('CX-02 两个入口不丢草稿，不切换预选，配置 OpenCode 后不再提示', async () => {
    const trees = useTreeStore();
    const branches = useBranchStore();
    await trees.fetchTrees();
    const session = await trees.openSession('default', 'codex');
    const id = session.root_branch.id;
    await branches.loadBranch(id);
    const open = vi.fn();
    const submit = vi.spyOn(server.api, 'submitQuestion');
    view = mount(Composer, {
      props: { branchId: id },
      global: { provide: { [navigation.openConnectionKey as symbol]: open } },
    });
    await view.get('textarea').setValue('保留这段首问');
    await action('配置 Codex').trigger('click');
    await action('配置 OpenCode').trigger('click');
    expect(open.mock.calls).toEqual([['codex'], ['opencode']]);
    await view.get('textarea').trigger('keydown', { key: 'Enter' });
    expect(submit).not.toHaveBeenCalled();
    await server.api.opencode({ action: 'login', data: { kind: 'console' } });
    await store.refreshCapabilities();
    const model = store.harness('opencode')!.models.find((m) => m.source === 'go')!;
    await store.patchGlobalSettings({
      harness_preferences: {
        opencode: {
          model: model.id,
          effort: 'default',
          hidden_models: [],
          visible_models: { [model.connection_id!]: [model.id] },
        },
      },
    });
    await flushPromises();
    expect(store.askableHarnessIds).toEqual(['opencode']);
    expect(view.find('[data-testid="harness-setup"]').exists()).toBe(false);
    expect(branches.getDraft(id)).toBe('保留这段首问');
    expect(branches.combo(id).harnessId).toBe('codex');
    expect(submit).not.toHaveBeenCalled();
    await view.get('[data-testid="composer-toggle"]').trigger('click');
    await view.get('[data-testid="harness-picker-trigger"]').trigger('click');
    await view.get('[data-testid="harness-option-opencode"]').trigger('click');
    await flushPromises();
    expect(branches.combo(id).harnessId).toBe('opencode');
    expect(branches.getDraft(id)).toBe('保留这段首问');
    await branches.submitQuestion(id);
    expect(submit).toHaveBeenCalledWith(
      id,
      expect.objectContaining({ harness_id: 'opencode', model: model.id }),
      expect.any(String),
    );
  });

  it('远端空白会话仅提供可在工作台管理的两个连接入口', async () => {
    vi.spyOn(navigation, 'localClient').mockReturnValue(false);
    const trees = useTreeStore();
    await trees.fetchTrees();
    const session = await trees.openSession('default', 'codex');
    const id = session.root_branch.id;
    await useBranchStore().loadBranch(id);
    const open = vi.fn();
    view = mount(Composer, {
      props: { branchId: id },
      global: { provide: { [navigation.openConnectionKey as symbol]: open } },
    });
    const setup = view.get('[data-testid="harness-setup"]');
    expect(setup.text()).not.toContain('Codex');
    expect(setup.text()).not.toContain('OpenCode');
    await action('配置 Antigravity').trigger('click');
    await action('配置 DeepSeek Harness').trigger('click');
    expect(open.mock.calls).toEqual([['antigravity'], ['dsh']]);
  });

  it('CX-02 旧节点只修复已绑定的服务', async () => {
    const [tree] = await useTreeStore().fetchTrees();
    await useBranchStore().loadBranch(tree.root_branch_id);
    view = mount(Composer, { props: { branchId: tree.root_branch_id } });
    const repair = view.get('[data-testid="harness-setup"]');
    expect(repair.text()).toContain('配置 Codex');
    expect(repair.text()).not.toContain('OpenCode');
    expect(view.find('[data-testid="harness-picker-trigger"]').exists()).toBe(false);
  });

  it('CX-03 WSL 提示只用 Linux，可直接安装，不提前登录', async () => {
    missing();
    const calls = await show();
    expect(view.text()).toContain('当前 WSL');
    expect(view.text()).toContain('Linux 版');
    expect(view.find('[data-testid="codex-login-btn"]').exists()).toBe(false);
    await action('一键安装 Codex CLI').trigger('click');
    expect(calls).toHaveBeenLastCalledWith({ action: 'install', data: { target: 'cli' } });
  });

  it('CX-04 候选只提交本次标识，失效的手动选择会保留', async () => {
    missing();
    state.mode = 'manual';
    state.program.manual_path = '/以前的目录/codex';
    state.candidates = [
      { candidate_id: 'one', path: '/桌面端/codex', version: '0.178.0', source: 'desktop' },
    ];
    state.installable = false;
    const calls = await show();
    expect(view.get<HTMLInputElement>('#codex-program-path').element.value).toBe(
      '/以前的目录/codex',
    );
    expect(view.text()).toContain('桌面端内置程序');
    expect(view.text()).not.toContain('一键安装 Codex CLI');
    expect(calls).toHaveBeenCalledTimes(1);
    await action('改用此程序').trigger('click');
    expect(calls).toHaveBeenLastCalledWith({ action: 'select', data: { candidate_id: 'one' } });
    await flushPromises();
    await action('恢复自动检测').trigger('click');
    expect(calls).toHaveBeenLastCalledWith({ action: 'program', data: { codex_path: '' } });
  });

  it('CX-05 仅缺连接组件可以独立补装，未认证也不重装 CLI', async () => {
    state.adapter = { ...state.adapter, status: 'missing', version: null, path: null };
    const calls = await show();
    expect(view.text()).not.toContain('一键安装 Codex CLI');
    expect(view.find('[data-testid="codex-login-btn"]').exists()).toBe(false);
    state.adapter.status = 'ready';
    server.state.capabilities.auth_status = 'unauthenticated';
    await store.refreshCapabilities();
    await action('准备连接组件').trigger('click');
    expect(calls).toHaveBeenLastCalledWith({ action: 'install', data: { target: 'adapter' } });
    await flushPromises();
    expect(view.text()).not.toContain('一键安装 Codex CLI');
    expect(view.get('[data-testid="codex-login-btn"]').text()).toBe('登录');
  });

  it('CX-06/07 进度来自实际读数，只取消显示的任务，复检时无法取消', async () => {
    missing();
    const job = state.installation;
    Object.assign(job, {
      task_id: 'task-a',
      stage: 'downloading',
      source: 'domestic',
      downloaded: 429,
      total: 1000,
      cancellable: true,
    });
    view = mount(CodexInstall, { props: { state, installing: true, disabled: false } });
    expect(view.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('42');
    expect(view.text()).toContain('国内镜像');
    await action('取消下载').trigger('click');
    expect(view.emitted('command')).toEqual([
      [{ action: 'install/cancel', data: { task_id: 'task-a' } }],
    ]);
    await view.setProps({
      state: { ...state, installation: { ...job, total: null, detail: 'reconnecting' } },
    });
    expect(view.get('[role="progressbar"]').attributes('aria-valuenow')).toBeUndefined();
    expect(view.text()).toContain('正在重连');
    await view.setProps({
      state: { ...state, installation: { ...job, stage: 'checking', cancellable: false } },
    });
    expect(view.text()).toContain('正在复检');
    expect(view.text()).not.toContain('取消下载');
    expect(view.text()).not.toContain('安装完成');
    await view.setProps({
      state: { ...state, installation: { ...job, stage: 'failed', error: 'INSTALL_INTEGRITY' } },
      installing: false,
    });
    expect(view.get('[role="alert"]').text()).toContain('完整性');
    await action('重试安装').trigger('click');
    expect(view.emitted('command')?.at(-1)).toEqual([
      { action: 'install', data: { target: 'cli' } },
    ]);
  });

  it('CX-08 其他窗口发起任务后切换刷新间隔，保留正在输入的手动路径', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    missing();
    const calls = await show();
    const input = view.get<HTMLInputElement>('#codex-program-path');
    await input.setValue('/未提交的路径');
    Object.assign(state.installation, {
      task_id: 'elsewhere',
      stage: 'downloading',
      total: 100,
      downloaded: 9,
      cancellable: true,
    });
    await vi.advanceTimersByTimeAsync(5000);
    expect(view.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('9');
    state.installation.downloaded = 15;
    await vi.advanceTimersByTimeAsync(350);
    await nextTick();
    expect(view.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('15');
    expect(input.element.value).toBe('/未提交的路径');
    expect(calls.mock.calls.map(([cmd]) => cmd.action)).toEqual(['status', 'status', 'status']);
  });

  it('CX-04 检测期间收起下载按钮，失败后保留输入和已生效选择', async () => {
    missing();
    const calls = await show();
    let reject: (reason: Error) => void = () => {};
    calls.mockImplementationOnce(
      () =>
        new Promise<CodexState>((_, fail) => {
          reject = fail;
        }),
    );
    const input = view.get<HTMLInputElement>('#codex-program-path');
    await input.setValue('/临时路径/codex');
    await input.element.form!.dispatchEvent(new Event('submit', { cancelable: true }));
    await nextTick();
    expect(view.text()).toContain('正在检测程序和连接组件');
    expect(view.text()).not.toContain('一键安装 Codex CLI');
    reject(new Error('检测未通过'));
    await flushPromises();
    expect(view.get('[role=alert]').text()).toBe('检测未通过');
    expect(view.text()).toContain('一键安装 Codex CLI');
    expect(input.element.value).toBe('/临时路径/codex');
    expect(store.globalSettings.codex_path).toBe('');
  });

  it('CX-08 局域网不请求本机程序状态，不展示路径和管理操作', async () => {
    vi.spyOn(navigation, 'localClient').mockReturnValue(false);
    const calls = await show();
    expect(calls).not.toHaveBeenCalled();
    expect(view.text()).toContain('请在运行 CurioTree 的电脑上配置');
    expect(view.find('input').exists()).toBe(false);
    expect(view.find('button').exists()).toBe(false);
  });

  it('Codex 连接页统一 OpenCode 风格并使用单色官方图标', async () => {
    server.state.capabilities.auth_status = 'authenticated';
    server.state.capabilities.models = [
      {
        id: 'gpt-5-codex',
        label: 'GPT-5 Codex',
        available: true,
        supports_effort: true,
        efforts: [{ value: 'medium', label: '中' }],
      },
    ];
    await store.refreshCapabilities();
    await show();
    const headerButtons = view.get('header').findAll('button').map((b) => b.text());
    expect(headerButtons).toEqual(['重新检测']);
    expect(view.get('#codex-program-path').classes()).toEqual(expect.arrayContaining(['h-8', 'text-xs']));
    expect(view.get('#codex-acp-path').classes()).toEqual(expect.arrayContaining(['h-8', 'text-xs']));
    const codexIcon = view.getComponent(HarnessIcon);
    expect(codexIcon.props('harness')).toBe('codex');
    expect(codexIcon.get('svg').attributes('fill')).toBe('currentColor');
    await action('查看模型').trigger('click');
    expect(view.emitted('models')).toEqual([[]]);

    const openCodeIcon = mount(HarnessIcon, { props: { harness: 'opencode' } });
    expect(openCodeIcon.get('svg').attributes('fill')).toBe('currentColor');
    expect(openCodeIcon.findAll('path, rect').length).toBe(2);
    openCodeIcon.unmount();
  });
});
