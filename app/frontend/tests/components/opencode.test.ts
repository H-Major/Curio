import { openChild } from '../openChild';
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import OpenCodeSettings from '@/components/modals/opencode/OpenCodeSettings.vue';
import ConnectionForm from '@/components/modals/opencode/ConnectionForm.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import ModelCatalog from '@/components/modals/opencode/ModelCatalog.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import Composer from '@/components/workspace/Composer.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { buildMaterialsCacheKey } from '@/lib/attachmentHelpers';
import { sourceKey } from '@/lib/opencode';
import { useBranchStore, useSettingsStore, useTreeStore, useUsageStore } from '@/stores';
import type { ModelCapability, QuotaUsage } from '@/types/api';

function button(wrapper: VueWrapper | DOMWrapper<HTMLElement>, label: string) {
  const target = wrapper.findAll('button').find((btn) => btn.text() === label);
  if (!target) throw new Error('缺少操作 ' + label);
  return target;
}

describe('OpenCode 连接、问答展示和独立的后台用途', () => {
  let server: MockCurioServer;
  let settings: ReturnType<typeof useSettingsStore>;
  let usage: ReturnType<typeof useUsageStore>;
  const all = () => settings.harness('opencode')!.models;
  const shown = () => settings.modelsFor('opencode').map((m) => m.id);

  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(createPinia());
    server = new MockCurioServer({ persist: false });
    setTransportForTest({ api: server.api, ws: server.ws });
    settings = useSettingsStore();
    usage = useUsageStore();
    await settings.init();
  });

  afterEach(() => {
    server.clearAllTimers();
    vi.useRealTimers();
    setTransportForTest(null);
  });

  async function connect() {
    const state = await server.api.opencode({ action: 'login', data: { kind: 'console' } });
    await settings.refreshCapabilities();
    const q = state.connections[0].quota!;
    const go = all().find((m) => m.source === 'go')!;
    const zen = all().find((m) => m.source === 'zen')!;
    expect(go.native_id).not.toBe(zen.native_id);
    expect(go.id).not.toBe(zen.id);
    expect(go.pool_id).not.toBe(zen.pool_id);
    return { go, zen, q };
  }

  async function choose(model: ModelCapability, visible: ModelCapability[] = []) {
    await settings.patchGlobalSettings({
      harness_preferences: {
        opencode: {
          model: model.id,
          effort: model.supports_effort ? 'default' : null,
          hidden_models: [],
          visible_models: { [model.connection_id!]: visible.map((m) => m.id) },
        },
      },
    });
  }

  it('在空白根会话切换 Harness 并保留首问，提交后锁定，下一棵树独立创建', async () => {
    const { go } = await connect();
    await choose(go, [go]);
    const trees = useTreeStore();
    const branches = useBranchStore();
    await trees.fetchTrees();
    const session = await trees.openSession('default', 'codex');
    const id = session.root_branch.id;
    await branches.loadBranch(id);
    const composer = mount(Composer, { props: { branchId: id } });
    try {
      expect(composer.get('[data-testid="composer-section"]').attributes('data-expanded')).toBe('false');
      await composer.get('textarea').setValue('这是我的第一问');
      await composer.get('[data-testid="composer-toggle"]').trigger('click');
      await composer.get('[data-testid="harness-picker-trigger"]').trigger('click');
      await composer.get('[data-testid="harness-option-opencode"]').trigger('click');
      await flushPromises();
      expect(branches.combo(id)).toMatchObject({ harnessId: 'opencode', model: go.id });
      expect(branches.getDraft(id)).toBe('这是我的第一问');
      expect((await trees.openSession('default', 'codex')).root_branch.id).toBe(id);
      expect((await server.api.getBranch(id)).harness_id).toBe('opencode');
      const submit = vi.spyOn(server.api, 'submitQuestion');
      await branches.submitQuestion(id);
      expect(submit).toHaveBeenCalledWith(
        id, expect.objectContaining({ harness_id: 'opencode', model: go.id }), expect.any(String),
      );
      expect(settings.globalSettings.last_root_harness_id).toBe('opencode');
      expect(composer.find('[data-testid="harness-picker-trigger"]').exists()).toBe(false);
      expect((await server.api.getBranch(id)).title).toBe('这是我的第一问');
      await expect(branches.saveCombo(id, 'gpt-6-luna', 'low', 'codex')).rejects.toMatchObject({
        code: 'HARNESS_MISMATCH',
      });
      expect((await trees.openSession('default', 'opencode')).root_branch.id).not.toBe(id);
    } finally {
      composer.unmount();
      branches.resetAll();
    }
  });

  it('暂停远端调用时清除旧额度和迟到结果，保留模型选择，恢复后重新读取', async () => {
    const { go, q } = await connect();
    await choose(go, [go]);
    const active = { ...q, five_hour_percent: 41 };
    usage.applyQuota(active);
    expect(usage.quotaFor('', q.pool_id).five_hour_percent).toBe(41);
    const response = await server.api.getCapabilities();
    for (const model of response.harnesses!.find((h) => h.harness_id === 'opencode')!.models) {
      model.available = false;
    }
    settings.capabilities = response;
    expect(usage.quotaFor('', q.pool_id).pool_id).toBeNull();
    usage.applyQuota({ ...active, seq: q.seq + 1 });
    expect(usage.quotaFor('', q.pool_id).pool_id).toBeNull();
    expect(shown()).toEqual([go.id]);
    await settings.refreshCapabilities();
    usage.applyQuota(active);
    expect(usage.quotaFor('', q.pool_id).five_hour_percent).toBe(41);
    expect(settings.defaultsFor('opencode').model).toBe(go.id);
  });

  it('OC-02 连接、提供商和模型同页展示，页内跳转和切换分类保留程序路径', async () => {
    const wrapper = mount(SettingsModal, { props: { open: true } });
    const modal = new DOMWrapper(document.body);
    const outer = '[aria-controls="harness-settings-tabs"]';
    const current = () => modal.get('nav [aria-current="page"]').text();
    await button(modal, 'OpenCode').trigger('click');
    const path = '[aria-label="OpenCode 程序路径"]';
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(current()).toBe('OpenCode');
    expect(modal.get('main h2').text()).toBe('OpenCode');
    expect(modal.findAll('main [data-section] > header h3').map((el) => el.text())).toEqual([
      '连接',
      '服务商',
      '模型',
    ]);
    await modal.get(path).setValue('/test/opencode');
    expect(modal.text()).toContain('首次添加服务商时会自动启用。');
    expect(modal.text()).not.toContain('使用应用独立环境');
    expect(modal.text()).toContain('OpenCode Free');
    expect(modal.text()).toContain('还没有可用模型');
    await button(modal, '添加服务商').trigger('click');
    expect(document.activeElement).toBe(modal.get('#harness-providers').element);
    expect(current()).toBe('OpenCode');
    await modal.get(outer).trigger('click');
    expect(current()).toBe('Harness 设置');
    expect(modal.get(path).isVisible()).toBe(true);
    await button(modal, '模型与搜索').trigger('click');
    await button(modal, '前往 OpenCode 设置，管理连接、服务商和模型').trigger('click');
    await flushPromises();
    expect(current()).toBe('OpenCode');
    expect(document.activeElement).toBe(modal.get('#harness-connection').element);
    expect(modal.get<HTMLInputElement>(path).element.value).toBe('/test/opencode');
    await modal.get(outer).trigger('click');
    await wrapper.setProps({ open: false });
    await wrapper.setProps({ open: true });
    await flushPromises();
    expect(current()).toBe('OpenCode');
    expect(modal.get<HTMLInputElement>(path).element.value).toBe('');
    wrapper.unmount();
  });

  it.each([false, true])('SET-09 快捷定位等待模型区，期间切换分类 %s', async (leave) => {
    const { go } = await connect();
    const snapshot = await server.api.opencode({ action: 'status' });
    let release!: () => void;
    const delayed = new Promise<typeof snapshot>((resolve) => {
      release = () => resolve(snapshot);
    });
    const read = vi.spyOn(server.api, 'opencode').mockReturnValueOnce(delayed);
    const wrapper = mount(SettingsModal, { props: { open: true } });
    const modal = new DOMWrapper(document.body);
    try {
      await button(modal, '模型与搜索').trigger('click');
      await button(modal, '前往 OpenCode 设置，管理连接、服务商和模型').trigger('click');
      await vi.dynamicImportSettled();
      await flushPromises();
      expect(read).toHaveBeenCalledWith({ action: 'status' });
      expect(modal.find('#harness-models').exists()).toBe(false);
      if (leave) await button(modal, 'Codex').trigger('click');
      release();
      await flushPromises();
      if (leave) {
        expect(modal.get('main h2').text()).toBe('Codex');
        expect(document.activeElement?.id).not.toBe('harness-models');
        await button(modal, 'OpenCode').trigger('click');
        await flushPromises();
        expect(document.activeElement?.id).not.toBe('harness-models');
      } else {
        expect(document.activeElement).toBe(modal.get('#harness-models').element);
        await modal.get('[aria-label="查看 模拟工作区 的模型"]').trigger('click');
        await flushPromises();
        expect(document.activeElement?.id).toBe('provider-models-' + go.connection_id);
      }
    } finally {
      read.mockRestore();
      wrapper.unmount();
    }
  });

  it('OC-02 只有桌面端时由用户确认，复用后不下载、不自动导入，能恢复自动检测', async () => {
    const path = '/Applications/OpenCode.app/Contents/Resources/opencode-cli';
    const candidate_id = 'b'.repeat(64);
    server.state.opencode = {
      ...(await server.api.opencode({ action: 'status' })),
      platform: 'macos',
      version: null,
      error: 'OPENCODE_MISSING',
      program_source: null,
      program_path: null,
      desktop_candidate: { candidate_id, path, source: 'desktop', version: '2.6.0' },
    };
    const requests = vi.spyOn(server.api, 'opencode');
    const imports = vi.spyOn(server.api, 'localOpenCodeProviders');
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    expect(panel.text()).toContain('发现 OpenCode 桌面端 · v2.6.0');
    expect(panel.text()).toContain(path);
    expect(panel.text()).not.toContain('程序不可用');
    expect(panel.find('[aria-label="启用 OpenCode"]').exists()).toBe(false);
    await button(panel, '使用桌面端').trigger('click');
    await flushPromises();
    expect(requests).toHaveBeenCalledWith({ action: 'program', data: { candidate_id } });
    expect(requests).not.toHaveBeenCalledWith({ action: 'install' });
    expect(imports).not.toHaveBeenCalled();
    expect(panel.text()).toContain('程序就绪');
    expect(panel.text()).toContain('桌面端内置程序');
    expect(panel.text()).toContain('内置程序随 OpenCode 桌面端更新');
    expect(panel.text()).not.toContain('一键安装');
    expect(panel.text()).not.toContain('使用桌面端');
    expect(panel.get<HTMLInputElement>('#oc-program-path').element.value).toBe(path);
    await button(panel, '恢复自动检测').trigger('click');
    await flushPromises();
    expect(requests).toHaveBeenCalledWith({ action: 'program', data: { path: '' } });
    expect(panel.text()).toContain('本机已安装');
    expect(panel.get<HTMLInputElement>('#oc-program-path').element.value).toBe('');
    panel.unmount();
  });

  it('OC-02 支持输入桌面端安装目录，WSL 缺少程序时只提示 Linux 版', async () => {
    server.state.opencode = {
      ...(await server.api.opencode({ action: 'status' })),
      platform: 'wsl2',
      version: null,
      error: 'OPENCODE_MISSING',
      program_source: null,
      program_path: null,
    };
    const requests = vi.spyOn(server.api, 'opencode');
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    expect(panel.text()).toContain('当前 WSL');
    expect(panel.text()).toContain('Linux 程序路径');
    expect(panel.text()).toContain('一键安装 OpenCode');
    expect(panel.text()).not.toContain('使用桌面端');
    await panel.get('#oc-program-path').setValue(' /opt/OpenCode ');
    await panel.get('form').trigger('submit');
    await flushPromises();
    expect(requests).toHaveBeenCalledWith({ action: 'program', data: { path: '/opt/OpenCode' } });
    expect(panel.text()).toContain('桌面端内置程序');
    panel.unmount();
  });

  it('OC-02 已配置提供商时连接卡片不再显示环境与停用说明', async () => {
    await connect();
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    expect(panel.text()).toContain('查看服务商');
    expect(panel.text()).not.toContain('检测不会发送问题');
    expect(panel.text()).not.toContain('停用后保留提供商配置和对话记录');
    expect(panel.text()).not.toContain('首次添加服务商时会自动启用');
    panel.unmount();
  });

  it('OC-02 先选择问答默认，后续目录和新连接不会自动挤进问答菜单', async () => {
    expect(settings.availableHarnessIds).not.toContain('opencode');
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    const terms = 'a[href="https://opencode.ai/docs/console/models/"]';
    expect(panel.text()).toContain('可能会保存你的对话');
    expect(panel.get(terms).text()).toBe('免费模型条款');
    await panel.get('[aria-label="添加 OpenCode Free"]').trigger('click');
    await flushPromises();
    const details = panel.get('article details');
    expect(details.text()).toContain('可能会保存你的对话');
    expect(details.get(terms).text()).toBe('查看条款');
    expect(all()).toHaveLength(2);
    expect(shown()).toEqual([]);
    await panel.get('[aria-label="查看 OpenCode Free 的模型"]').trigger('click');
    expect(panel.find('[id^="provider-models-"]').exists()).toBe(true);
    const first = all()[0];
    expect(first.efforts.map((e) => e.value)).toEqual(['default', 'low', 'medium', 'high', 'xhigh', 'max']);
    await button(panel, '设为默认').trigger('click');
    await button(panel, '保存默认').trigger('click');
    await flushPromises();
    expect(settings.defaultsFor('opencode')).toEqual({ model: first.id, effort: 'default' });
    expect(settings.availableHarnessIds).toContain('opencode');
    expect(shown()).toEqual([first.id]);
    const search = panel.get('[aria-label="搜索 OpenCode 模型"]');
    await search.setValue('trial-2');
    await button(panel, '全选').trigger('click');
    await flushPromises();
    expect(shown()).toHaveLength(2);
    await button(panel, '全不选').trigger('click');
    await flushPromises();
    expect(shown()).toEqual([first.id]);
    await search.setValue('');
    await connect();
    await settings.init();
    expect(all().length).toBeGreaterThan(2);
    expect(shown()).toEqual([first.id]);
    expect(settings.globalSettings.first_use_confirmed).toBe(false);
    panel.unmount();
  });

  it('OC-02 逐模型保存、恢复档位，保护当前默认，区分同名来源', async () => {
    const { go, zen } = await connect();
    await choose(go, [zen]);
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    const edit = () => panel.get('[aria-label="配置思考强度 ' + go.label + '"]').trigger('click');
    const levels = (id: string) => all().find((m) => m.id === id)!.efforts.map((e) => e.value);
    const click = (name: string) => button(panel, name).trigger('click');
    await edit();
    expect(button(panel, 'default（默认）').attributes('disabled')).toBeDefined();
    await click('high');
    await click('low');
    const input = panel.get('[aria-label="新增思考强度"]');
    await input.setValue('bad/id');
    expect(button(panel, '添加').attributes('disabled')).toBeDefined();
    await input.setValue('quick');
    await click('添加');
    await click('保存');
    await flushPromises();
    expect(levels(go.id)).toEqual(['default', 'low', 'quick']);
    expect(levels(zen.id)).toEqual(['default', 'high']);
    await click('改思考强度');
    await panel.get('[aria-label="默认思考强度"]').setValue('quick');
    await click('保存默认');
    await flushPromises();
    await edit();
    await click('恢复默认列表');
    expect(panel.text()).toContain('默认模型');
    expect(button(panel, '保存').attributes('disabled')).toBeDefined();
    await click('取消');
    await choose(go, [go, zen]);
    await edit();
    await click('恢复默认列表');
    await click('保存');
    await flushPromises();
    expect(levels(go.id)).toEqual(['default', 'high']);
    expect(all().find((m) => m.id === go.id)?.effort_source).toBe('native');
    panel.unmount();
  });

  it('OC-02 自定义地址更改时清除认证输入，保存只传专用接口', async () => {
    const state = await server.api.opencode({ action: 'status' });
    const form = mount(ConnectionForm, {
      props: {
        provider: 'custom',
        state,
        busy: false,
        submit: async (cmd) => {
          await server.api.opencode(cmd);
          return true;
        },
      },
    });
    const url = form.get('input[type="url"]');
    await url.setValue('https://example.com/v1');
    const password = form.get<HTMLInputElement>('input[type="password"]');
    const secret = 'synthetic-only-test';
    await password.setValue(secret);
    await form.get('input[type="checkbox"]').setValue(true);
    await url.setValue('https://gateway.example.com/v1');
    expect(password.element.value).toBe('');
    expect(form.get('button[type="submit"]').attributes('disabled')).toBeDefined();
    await form.get('input[placeholder="填写服务商提供的模型名称/ID"]').setValue('model');
    await password.setValue(secret);
    await form.get('input[type="checkbox"]').setValue(true);
    await form.get('form').trigger('submit');
    await flushPromises();
    expect(password.element.value).toBe('');
    expect(server.state.opencode?.connections[0].base_url).toBe('https://gateway.example.com/v1');
    expect(
      JSON.stringify([form.emitted('close'), settings.$state, server.state, localStorage]),
    ).not.toContain(secret);
    form.unmount();
  });

  it('OC-02 提供商从列表直接添加，启停与共享独立，确认删除后可重新添加', async () => {
    const panel = mount(OpenCodeSettings);
    const body = new DOMWrapper(document.body);
    await flushPromises();
    expect(panel.get('[aria-label="添加 OpenCode"]').text()).toContain('Go / Zen');
    expect(panel.get('[aria-label="添加 自定义服务商"]').text()).toContain('OpenAI 兼容');
    const search = panel.get('[aria-label="搜索服务商"]');
    await search.setValue('moonshotai-cn');
    expect(panel.find('[aria-label="添加 DeepSeek"]').exists()).toBe(false);
    await panel.get('[aria-label="添加 月之暗面"]').trigger('click');
    expect(body.get('[role="dialog"]').text()).toContain('添加 月之暗面');
    expect(body.find('select').exists()).toBe(false);
    await body.get('input[type="password"]').setValue('synthetic-test-value');
    await body.get('form').trigger('submit');
    await flushPromises();
    expect(body.find('input[type="password"]').exists()).toBe(false);
    expect(panel.find('[aria-label="添加 月之暗面"]').exists()).toBe(false);
    const moonshot = all()[0];
    await choose(moonshot);
    await panel.get('[aria-label="添加 OpenCode Free"]').trigger('click');
    await flushPromises();
    expect(panel.findAll('article')).toHaveLength(2);
    const toggle = panel.get('[aria-label="启用 月之暗面"]');
    await toggle.trigger('click');
    await flushPromises();
    expect(toggle.attributes('aria-checked')).toBe('false');
    expect(shown()).toEqual([]);
    expect(all().every((m) => m.source === 'free')).toBe(true);
    expect(settings.availableHarnessIds).not.toContain('opencode');
    expect(settings.defaultsFor('opencode').model).toBe(moonshot.id);
    await toggle.trigger('click');
    await flushPromises();
    expect(shown()).toEqual([moonshot.id]);
    const share = panel.get('[aria-label="允许局域网使用 月之暗面"]');
    expect(share.attributes('aria-checked')).toBe('false');
    await share.trigger('click');
    expect(body.get('[role="dialog"]').text()).toContain('允许局域网使用「月之暗面」');
    expect(body.get('[role="dialog"]').text()).not.toContain('费用');
    await button(body, '取消').trigger('click');
    expect(share.attributes('aria-checked')).toBe('false');
    const del = panel.get('[aria-label="删除 月之暗面"]');
    await del.trigger('click');
    expect(body.text()).toContain('「默认模型」设置将会失效');
    await button(body, '取消').trigger('click');
    expect(shown()).toEqual([moonshot.id]);
    await del.trigger('click');
    await button(body, '删除').trigger('click');
    await flushPromises();
    expect(shown()).toEqual([]);
    expect(panel.findAll('article')).toHaveLength(1);
    expect(panel.find('[aria-label="添加 月之暗面"]').exists()).toBe(true);
    panel.unmount();
  });

  it('OC-02 从本机导入仅按需读取并提交所选标识，保留手动添加入口及原模型偏好', async () => {
    const list = vi.spyOn(server.api, 'localOpenCodeProviders');
    const commands = vi.spyOn(server.api, 'opencode');
    const panel = mount(OpenCodeSettings);
    const body = new DOMWrapper(document.body);
    await flushPromises();
    expect(list).not.toHaveBeenCalled();
    await button(panel, '从本机导入').trigger('click');
    await flushPromises();
    expect(list).toHaveBeenCalledOnce();
    const dialog = () => body.get('[role="dialog"][aria-label="从本机导入"]');
    expect(dialog().text()).toContain('localhost:11434');
    expect(dialog().find('input[type="password"]').exists()).toBe(false);
    await dialog().get('[aria-label="导入 DeepSeek"]').trigger('click');
    await flushPromises();
    expect(commands).toHaveBeenCalledWith({ action: 'import', id: 'mock-deepseek' });
    expect(body.find('[role="dialog"]').exists()).toBe(false);
    expect(panel.find('[aria-label="删除 DeepSeek"]').exists()).toBe(true);
    expect(panel.find('[aria-label="添加 DeepSeek"]').exists()).toBe(false);
    expect(panel.find('[aria-label="添加 OpenCode Free"]').exists()).toBe(true);
    expect(all()[0].native_id).toBe('deepseek/chat');
    expect(shown()).toEqual([]);
    expect(settings.defaultsFor('opencode').model).toBeNull();
    await button(panel, '从本机导入').trigger('click');
    await flushPromises();
    expect(dialog().text()).toContain('已添加');
    expect(dialog().find('[aria-label="导入 DeepSeek"]').exists()).toBe(false);
    await dialog().get('[aria-label="关闭弹窗"]').trigger('click');
    expect(panel.findAll('article')).toHaveLength(1);
    panel.unmount();
  });

  it('OC-02 本机列表支持空状态、刷新和错误恢复，局域网设备没有导入入口', async () => {
    const list = vi
      .spyOn(server.api, 'localOpenCodeProviders')
      .mockResolvedValueOnce([])
      .mockRejectedValueOnce(new Error('读取失败'));
    const panel = mount(OpenCodeSettings);
    const body = new DOMWrapper(document.body);
    await flushPromises();
    await button(panel, '从本机导入').trigger('click');
    await flushPromises();
    expect(body.text()).toContain('没有找到本机已保存的服务商');
    await button(body, '刷新列表').trigger('click');
    await flushPromises();
    expect(body.get('[role="alert"]').text()).toContain('读取失败');
    await button(body, '刷新列表').trigger('click');
    await flushPromises();
    expect(body.find('[aria-label="导入 OpenCode"]').exists()).toBe(true);
    panel.unmount();
    server.state.opencode!.local = false;
    const remote = mount(OpenCodeSettings);
    await flushPromises();
    expect(remote.text()).not.toContain('从本机导入');
    expect(list).toHaveBeenCalledTimes(3);
    remote.unmount();
  });

  it('OC-05 分组、同名模型、全选与其他提供商的展示范围相互独立', async () => {
    const { go } = await connect();
    await choose(go);
    await server.api.opencode({ action: 'connect', data: { kind: 'free' } });
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    const free = panel.get('section[aria-label="OpenCode Free 模型"]');
    const account = panel.get('section[aria-label="OpenCode · 模拟工作区 模型"]');
    expect(free.findAll('input[type=checkbox]')).toHaveLength(2);
    expect(account.findAll('input[type=checkbox]')).toHaveLength(3);
    await free.get('button[aria-expanded]').trigger('click');
    expect(free.text()).not.toContain('trial-2');
    const search = panel.get('[aria-label="搜索 OpenCode 模型"]');
    await search.setValue('opencode free');
    expect(panel.text()).toContain('trial-2');
    expect(panel.text()).not.toContain('opencode-go');
    await button(panel, '全选').trigger('click');
    await flushPromises();
    expect(shown()).toHaveLength(3);
    await search.setValue('');
    const accountTrial = all().find(
      (m) => m.source === 'free' && m.connection_id === go.connection_id,
    )!;
    expect(shown()).not.toContain(accountTrial.id);
    await free.get('button[aria-expanded]').trigger('click');
    await free.get('input[type=checkbox]').setValue(false);
    await flushPromises();
    expect(shown()).toHaveLength(2);
    expect(shown()).toContain(go.id);
    expect(shown()).not.toContain(accountTrial.id);
    panel.unmount();
  });

  it('OC-05 隐藏有用途的模型须先确认，所有选择器同步移除，恢复展示不恢复调用', async () => {
    const { go, zen } = await connect();
    await choose(go, [zen]);
    await settings.patchGlobalSettings({
      title_config: {
        harness_id: 'opencode',
        model: go.id,
        effort: 'default',
        connection_id: go.connection_id,
        source: go.source,
      },
      branch_summary: { harness_id: 'opencode', model: go.id },
    });
    const panel = mount(OpenCodeSettings);
    const body = new DOMWrapper(document.body);
    await flushPromises();
    const input = panel.get<HTMLInputElement>('[aria-label="显示 ' + go.label + '"]');
    await input.setValue(false);
    expect(body.text()).toContain('默认模型、自动起标题、长对话自动总结');
    expect(input.element.checked).toBe(true);
    await button(body, '取消').trigger('click');
    expect(settings.defaultsFor('opencode').model).toBe(go.id);
    await input.setValue(false);
    await button(body, '清空并隐藏').trigger('click');
    await flushPromises();
    expect(input.element.checked).toBe(false);
    await settings.init();
    expect(settings.defaultsFor('opencode').model).toBeNull();
    expect(settings.globalSettings.title_config).toBeNull();
    expect(settings.globalSettings.branch_summary).toBeNull();
    expect(shown()).toEqual([zen.id]);
    const menu = mount(ModelEffortPicker, {
      props: { harnessId: 'opencode', model: go.id, effort: 'default' },
    });
    expect(menu.text()).toContain('请重选模型');
    await menu.get('[aria-label="选择模型"]').trigger('click');
    expect(menu.text()).not.toContain(go.label);
    expect(menu.text()).toContain(zen.label);
    const summary = mount(BranchSummarySettings);
    await summary.get('[aria-label="长对话自动总结 Harness"]').setValue('opencode');
    expect(summary.get('[aria-label="长对话自动总结服务商"]').text()).not.toContain('Go');
    const title = mount(AuxiliaryModelSettings);
    await title.get('[aria-label="自动起标题 Harness"]').setValue('opencode');
    expect(title.get('[aria-label="自动起标题服务商"]').text()).not.toContain('Go');
    await input.setValue(true);
    await flushPromises();
    expect(summary.get('[aria-label="长对话自动总结服务商"]').text()).toContain('Go');
    expect(title.get('[aria-label="自动起标题服务商"]').text()).toContain('Go');
    expect(settings.globalSettings.title_config).toBeNull();
    expect(settings.globalSettings.branch_summary).toBeNull();
    for (const wrapper of [panel, menu, summary, title]) wrapper.unmount();
  });

  it('OC-05 标题和摘要分别选定完整组合后自动保存，摘要不能选择隐藏项', async () => {
    const { go, zen } = await connect();
    const trial = all().find((m) => m.source === 'free')!;
    await choose(go, [zen]);
    const form = mount(AuxiliaryModelSettings);
    const harness = form.get('select[aria-label="自动起标题 Harness"]');
    const source = 'select[aria-label="自动起标题服务商"]';
    const picker = '[data-testid="model-picker-trigger"]';
    expect(form.find(source).exists()).toBe(false);
    await harness.setValue('opencode');
    expect(form.get(picker).attributes('disabled')).toBeDefined();
    await form.get(source).setValue(sourceKey(zen));
    await form.get(picker).trigger('click');
    expect(form.find('[data-testid="model-option-' + go.id + '"]').exists()).toBe(false);
    await form.get('[data-testid="model-option-' + zen.id + '"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toBeFalsy();
    await form.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await form.get('[data-testid="effort-option-high"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toEqual({
      harness_id: 'opencode',
      model: zen.id,
      effort: 'high',
      connection_id: zen.connection_id,
      source: 'zen',
    });
    await expect(choose(go, [go])).rejects.toMatchObject({ code: 'MODEL_VISIBILITY_CONFLICT' });
    await harness.setValue('codex');
    expect(form.find(source).exists()).toBe(false);
    await harness.setValue('opencode');
    expect(form.get<HTMLSelectElement>(source).element.value).toBe('');
    const summary = mount(BranchSummarySettings);
    await summary.get('[aria-label="长对话自动总结 Harness"]').setValue('opencode');
    await summary.get('[aria-label="长对话自动总结服务商"]').setValue(sourceKey(zen));
    await expect(
      settings.patchGlobalSettings({
        branch_summary: { harness_id: 'opencode', model: trial.id },
      }),
    ).rejects.toMatchObject({ code: 'MODEL_VISIBILITY_CONFLICT' });
    await summary.get(picker).trigger('click');
    expect(summary.text()).not.toContain(trial.label);
    await summary.get('[data-testid="model-option-' + zen.id + '"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toBeFalsy();
    await summary.get('[aria-label="长对话自动总结思考强度"]').trigger('click');
    await summary.get('[data-testid="effort-option-default"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toEqual({
      harness_id: 'opencode',
      model: zen.id,
      effort: 'default',
    });
    expect(settings.globalSettings.title_config?.effort).toBe('high');
    expect(form.get<HTMLSelectElement>(source).element.value).toBe('');
    expect(form.get(picker).attributes('disabled')).toBeDefined();
    expect(shown()).not.toContain(trial.id);
    await button(form, '清空').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toBeNull();
    expect(settings.globalSettings.branch_summary?.model).toBe(zen.id);
    form.unmount();
    summary.unmount();
  });

  it('OC-03 Go 比较三个原始窗口，切池时忽略迟到值，Codex 无月额度', async () => {
    const { go, zen, q } = await connect();
    const bar = mount(UsageBar, {
      props: { harnessId: 'opencode', branchId: 'new-node', modelId: go.id, mode: 'expanded' },
    });
    let seq = 0;
    async function update(data: Partial<QuotaUsage>) {
      usage.applyQuota({ ...q, ...data, seq: ++seq });
      await flushPromises();
    }
    await update({});
    expect(bar.text()).toContain('本月剩余最低');
    expect(bar.text()).toContain('18%');
    await bar.setProps({ mode: 'collapsed' });
    expect(bar.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('18');
    await bar.setProps({ mode: 'expanded' });
    await update({ five_hour_percent: 41.6, week_percent: 41.5, monthly_percent: 41.5 });
    expect(bar.text()).toContain('本周剩余最低');
    await update({ five_hour_percent: 0, week_percent: 0, monthly_percent: 0 });
    expect(bar.text()).toContain('5 小时剩余最低');
    expect(bar.text()).toContain('0%');
    await update({ five_hour_percent: null, week_percent: null, monthly_percent: null });
    expect(bar.find('[aria-label="剩余额度"]').exists()).toBe(false);
    await bar.setProps({ modelId: zen.id });
    await update({ monthly_percent: 0 });
    expect(bar.find('[role="progressbar"]').exists()).toBe(false);
    await bar.setProps({ harnessId: 'codex', branchId: null, modelId: null });
    usage.quota = { ...q, pool_id: 'codex:primary' };
    await flushPromises();
    expect(bar.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('42');
    bar.unmount();
  });

  it('OC-03 无推送时每个窗口仍单独过期，忽略未支持的窗口', async () => {
    const { go, q } = await connect();
    vi.useFakeTimers();
    usage.applyQuota({
      ...q,
      supported_usage_fields: { context: true, five_hour: true, week: false, monthly: true },
      week_percent: 0,
      resets_at: { monthly: Date.now() + 1000 },
      expires_at: { five_hour: Date.now() + 2000 },
    });
    const bar = mount(UsageBar, {
      props: { harnessId: 'opencode', modelId: go.id, mode: 'expanded' },
    });
    expect(bar.text()).toContain('本月剩余最低');
    await vi.advanceTimersByTimeAsync(1000);
    expect(bar.text()).toContain('5 小时剩余最低');
    await vi.advanceTimersByTimeAsync(1000);
    expect(bar.find('[aria-label="剩余额度"]').exists()).toBe(false);
    bar.unmount();
  });

  it('OC-05 断开筛选中的来源后仍能看到其余模型', async () => {
    const { go } = await connect();
    const state = await server.api.opencode({ action: 'connect', data: { kind: 'free' } });
    await settings.refreshCapabilities();
    const catalog = mount(ModelCatalog, {
      props: { connections: state.connections, providers: state.providers, disabled: false, submit: vi.fn() },
    });
    const filter = 'select[aria-label="筛选来源"]';
    await catalog.get(filter).setValue('go');
    expect(catalog.text()).toContain('opencode-go/');
    const left = await server.api.opencode({ action: 'disconnect', id: go.connection_id! });
    await settings.refreshCapabilities();
    await catalog.setProps({ connections: left.connections });
    expect(catalog.find(filter).exists()).toBe(false);
    expect(catalog.text()).toContain('trial-2');
    catalog.unmount();
  });

  it('OC-04 继承资料与搜索各自按模型能力判断，资料不可读时保留问题和重点', async () => {
    const { go } = await connect();
    await choose(go);
    const branches = useBranchStore();
    const draft = await openChild('b-root', { kind: 'answer', message_version_id: 'answer' });
    Object.assign(draft, {
      harnessId: settings.activeHarnessId,
      question: '分析文件',
      focusAttachmentIds: ['item'],
    });
    const key = buildMaterialsCacheKey('b-root', { fork_version_id: 'answer' });
    branches.materialsByKey[key] = {
      branch_id: 'parent',
      tip_version_id: 'answer',
      available_count: 1,
      items: [
        {
          origin: 'inherited',
          source_branch_id: 'parent',
          source_question_message_id: 'question',
          source_question_version_id: 'version',
          attachment_id: 'item',
          name: 'note.txt',
          extension: 'txt',
          media_type: 'text/plain',
          size_bytes: 1,
          availability: 'available',
          preview_kind: 'text',
        },
      ],
    };
    const panel = mount(Composer, {
      props: { branchId: 'b-root', child: draft },
      global: { stubs: { teleport: true } },
    });
    try {
      branches.setChildHarness('opencode');
      await flushPromises();
      const submit = '[data-testid="composer-send-button"]';
      expect(panel.get(submit).attributes('disabled')).toBeUndefined();
      expect(panel.get('[data-testid="composer-file-input"]').attributes('accept')).toContain(
        '.txt',
      );
      expect(panel.text()).not.toContain('已关闭联网搜索');
      expect(panel.text()).not.toContain('当前模型不支持联网搜索');
      const model = settings.harness('opencode')!.models.find((m) => m.id === go.id)!;
      model.read_search_available = false;
      await flushPromises();
      expect(panel.get(submit).attributes('disabled')).toBeDefined();
      branches.materialsByKey[key]!.items[0]!.extension = 'png';
      model.files!.native_image_extensions = ['png'];
      await flushPromises();
      expect(panel.get(submit).attributes('disabled')).toBeUndefined();
      branches.materialsByKey[key]!.items[0]!.extension = 'txt';
      model.files!.native_image_extensions = [];
      model.search_available = false;
      await flushPromises();
      expect(panel.text()).toContain('当前模型不支持联网搜索');
      expect(panel.get(submit).attributes('disabled')).toBeUndefined();
      await settings.setSearchEnabled(false);
      await flushPromises();
      expect(panel.text()).not.toContain('当前模型不支持联网搜索');
      expect(panel.get(submit).attributes('disabled')).toBeUndefined();
      model.files!.readable_extensions = [];
      model.files!.native_image_extensions = [];
      await flushPromises();
      await panel.get('[data-testid="composer-toggle"]').trigger('click');
      expect(panel.get('[data-testid="composer-attach-button"]').attributes('disabled')).toBeUndefined();
      expect(panel.get('[data-testid="composer-file-input"]').attributes('accept')).toContain('.txt');
      expect(panel.get(submit).attributes('disabled')).toBeDefined();
      expect(panel.text()).toContain('当前模型不支持读取这些附件');
      branches.setChildHarness(settings.activeHarnessId);
      await flushPromises();
      expect(panel.text()).not.toContain('当前模型不支持读取这些附件');
      expect(branches.childSession!.question).toBe('分析文件');
      expect(branches.childSession!.focusAttachmentIds).toEqual(['item']);
      expect(branches.materialsByKey[key].items[0].name).toBe('note.txt');
    } finally {
      branches.resetAll();
      panel.unmount();
    }
  });

  it('OC-03 模型菜单只显示名称，切换到免费模型后输入框不显示隐私警告', async () => {
    const { go, zen } = await connect();
    const trial = all().find((m) => m.source === 'free')!;
    await choose(go, [zen, trial]);
    const trees = useTreeStore();
    const branches = useBranchStore();
    await trees.fetchTrees();
    const session = await trees.openSession('default', 'opencode');
    const branchId = session.root_branch.id;
    await branches.loadBranch(branchId);
    const composer = mount(Composer, { props: { branchId } });
    try {
      await composer.get('[data-testid="composer-toggle"]').trigger('click');
      const menu = composer.getComponent(ModelEffortPicker);
      await menu.get('[data-testid="model-picker-trigger"]').trigger('click');
      const option = (model: ModelCapability) =>
        menu.get(`[data-testid="model-option-${model.id}"]`);
      for (const model of [go, zen, trial]) {
        expect(option(model).text()).toBe(model.label);
      }
      expect(composer.text()).not.toMatch(/计费|费用|扣余额|工作区余额/);
      expect(menu.text()).not.toContain('历史');
      await option(trial).trigger('click');
      await flushPromises();
      expect(branches.combo(branchId).model).toBe(trial.id);
      expect(composer.text()).not.toContain('可能会保存你的对话');
    } finally {
      composer.unmount();
      branches.resetAll();
    }
  });

  it('OC-05 停用最后一个提供商时仍能清空默认，恢复后保留原有勾选', async () => {
    const { go } = await connect();
    await choose(go);
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    const toggle = '[aria-label="启用 模拟工作区"]';
    await panel.get(toggle).trigger('click');
    await flushPromises();
    expect(panel.text()).toContain('还没有可用模型');
    expect(panel.find('[aria-label="搜索 OpenCode 模型"]').exists()).toBe(false);
    await button(panel, '清空默认').trigger('click');
    await flushPromises();
    expect(settings.defaultsFor('opencode').model).toBeNull();
    await button(panel, '前往服务商').trigger('click');
    expect(panel.emitted('navigate')).toEqual([['providers']]);
    await panel.get(toggle).trigger('click');
    await flushPromises();
    expect(shown()).toEqual([go.id]);
    expect(settings.defaultsFor('opencode').model).toBeNull();
    panel.unmount();
  });
});
