import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import DshSettings from '@/components/modals/dsh/DshSettings.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import Composer from '@/components/workspace/Composer.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import { useRunStore, useBranchStore, useSettingsStore, useTreeStore } from '@/stores';

let server: MockCurioServer;
let settings: ReturnType<typeof useSettingsStore>;
const all = () => settings.harness('dsh')!.models;
const shown = () => settings.modelsFor('dsh');
function button(panel: VueWrapper | DOMWrapper<HTMLElement>, label: string) {
  const target = panel.findAll('button').find((b) => b.text() === label);
  if (!target) throw new Error('缺少操作 ' + label);
  return target;
}
beforeEach(async () => {
  localStorage.clear();
  setActivePinia(createPinia());
  server = new MockCurioServer({ persist: false });
  setTransportForTest(server);
  settings = useSettingsStore();
  await settings.init();
});
afterEach(() => {
  server.clearAllTimers();
  useBranchStore().resetAll();
  setTransportForTest(null);
  vi.restoreAllMocks();
});
async function connect() {
  await server.api.dsh({ action: 'program', data: { path: '/mock/bin/agy' } });
  await server.api.dsh({
    action: 'connections',
    data: { kind: 'api_key', alias: '工作', key: 'example-only' },
  });
  await settings.refreshCapabilities();
}

it('直达设置时选中 Harness，连接与模型同页可用，打开设置不检查账号或提问', async () => {
  const preview = vi.spyOn(server.api, 'dshImports');
  const verify = vi.spyOn(server.api, 'verifyDsh');
  const dialog = mount(SettingsModal, { props: { open: true, connectionTarget: 'dsh' } });
  try {
    const body = new DOMWrapper(document.body);
    await vi.waitFor(() => expect(body.find('[data-testid="dsh-settings"]').exists()).toBe(true));
    expect(body.get('nav [aria-current="page"]').text()).toBe('DeepSeek Harness');
    expect(body.get('main h2').text()).toBe('DeepSeek Harness');
    expect(body.findAll('main [data-section] > header h3').map((el) => el.text())).toEqual([
      '连接',
      '模型',
    ]);
    const icon = dialog.getComponent(DshSettings).getComponent(HarnessIcon);
    expect(icon.props('harness')).toBe('dsh');
    expect(icon.attributes('fill')).toBe('currentColor');
    expect(icon.findAll('path')).toHaveLength(1);
    expect(icon.find('path[fill], image, linearGradient').exists()).toBe(false);
    expect(body.get('[data-section="connection"] h4').text()).toBe('Deepseek Harness');
    expect(body.text()).toContain('使用本机程序');
    expect(body.text()).not.toContain('一键安装 dsh CLI');
    expect(preview).not.toHaveBeenCalled();
    expect(verify).not.toHaveBeenCalled();
  } finally {
    dialog.unmount();
  }
});

it('点击才预览导入，确认后按连接启用、停用和断开', async () => {
  const preview = vi.spyOn(server.api, 'dshImports');
  const p = mount(DshSettings);
  try {
    await flushPromises();
    await button(p, '使用本机程序').trigger('click');
    await flushPromises();
    expect(p.text()).not.toContain('免密码');
    expect(preview).not.toHaveBeenCalled();
    await button(p, '从本机导入').trigger('click');
    await flushPromises();
    expect(preview).toHaveBeenCalledOnce();
    expect(p.text()).toContain('本机示例');
    expect(all()).toHaveLength(0);
    await button(p, '添加').trigger('click');
    await flushPromises();
    expect(shown()[0].native_id).toBe('example');
    await p.get('[data-section="connection"] input[type=checkbox]').setValue(false);
    await flushPromises();
    expect(shown()).toHaveLength(0);
    await button(p, '断开').trigger('click');
    await button(p, '确认断开').trigger('click');
    await flushPromises();
    expect(p.text()).not.toContain('本机示例');
  } finally {
    p.unmount();
  }
});
it('自定义地址预览与协议一致，切换表单清空密钥，登录需要核对身份', async () => {
  await connect();
  const p = mount(DshSettings);
  try {
    await flushPromises();
    await button(p, '自定义连接').trigger('click');
    await p.get('[aria-label="接口类型"]').setValue('anthropic_messages');
    await p.get('[aria-label="基础地址"]').setValue('http://localhost:1234');
    expect(p.text()).toContain('http://localhost:1234/v1/messages');
    await p.get('[aria-label="连接名称"]').setValue('自建');
    await p.get('[aria-label="模型 ID"]').setValue('local-test');
    await p.get('[aria-label="API Key"]').setValue('test-value-only');
    await p.get('form').trigger('submit');
    await flushPromises();
    expect(all()[2].native_id).toBe('local-test');
    expect(JSON.stringify([settings.$state, localStorage, server.state, p.text()])).not.toContain(
      'test-value-only',
    );
    await button(p, '登录 DeepSeek 账号').trigger('click');
    await p.get('[aria-label="连接名称"]').setValue('新账号');
    await p.get('form').trigger('submit');
    await flushPromises();
    expect(p.text()).toContain('d***o@example.test');
    expect(all()).toHaveLength(3);
    await button(p, '确认添加').trigger('click');
    await flushPromises();
    expect(all()).toHaveLength(5);
  } finally {
    p.unmount();
  }
});
it('无需配置 Codex 或全局默认即可切换到 Dsh，确认模型与强度后发送原草稿', async () => {
  await connect();
  const m = all()[0];
  const trees = useTreeStore();
  const branches = useBranchStore();
  await trees.fetchTrees();
  const id = (await trees.openSession('default', 'codex')).root_branch.id;
  await branches.loadBranch(id);
  const composer = mount(Composer, { props: { branchId: id } });
  try {
    await composer.get('textarea').setValue('这是我的第一问');
    await composer.get('[data-testid="composer-toggle"]').trigger('click');
    await composer.get('[data-testid="harness-picker-trigger"]').trigger('click');
    await composer.get('[data-testid="harness-option-dsh"]').trigger('click');
    await flushPromises();
    expect(composer.text()).not.toContain('确认当前组合');
    await composer.get('[data-testid="model-picker-trigger"]').trigger('click');
    await composer.get('[data-testid="model-option-' + m.id + '"]').trigger('click');
    await flushPromises();
    expect(branches.combo(id)).toMatchObject({
      harnessId: 'dsh',
      model: m.id,
      effort: null,
    });
    expect(settings.globalSettings.first_use_confirmed).toBe(false);
    expect(branches.getDraft(id)).toBe('这是我的第一问');
    const send = vi.spyOn(server.api, 'submitQuestion');
    await branches.submitQuestion(id);
    expect(send).toHaveBeenCalledWith(
      id,
      expect.objectContaining({ harness_id: 'dsh', model: m.id, effort: null }),
      expect.any(String),
    );
  } finally {
    composer.unmount();
  }
});

it('模型默认全选，工具需确认才验证，隐藏与默认、标题和摘要一致', async () => {
  await connect();
  const verify = vi.spyOn(server.api, 'verifyDsh');
  const panel = mount(DshSettings);
  try {
    await flushPromises();
    expect(shown()).toHaveLength(2);
    const [first] = all();
    const checkbox = panel.get<HTMLInputElement>('[data-section="models"] input[type=checkbox]');
    expect(checkbox.element.checked).toBe(true);
    await checkbox.setValue(false);
    await flushPromises();
    expect(shown().map((m) => m.id)).not.toContain(first.id);
    for (const component of [BranchSummarySettings, AuxiliaryModelSettings]) {
      const p = mount(component);
      await p.get('select').setValue('dsh');
      expect(p.text()).not.toContain(first.label);
      p.unmount();
    }
    await button(panel, '设为默认').trigger('click');
    await flushPromises();
    expect(shown()).toHaveLength(2);
    expect(settings.defaultsFor('dsh')).toEqual({ model: first.id, effort: null });
    await button(panel, '验证模型').trigger('click');
    expect(verify).not.toHaveBeenCalled();
    expect(panel.text()).toContain('产生费用');
    await button(panel, '确认发送一次').trigger('click');
    await flushPromises();
    expect(verify).toHaveBeenCalledOnce();
    expect(all()[0].search_available).toBe(true);
    expect(all()[1].search_available).toBe(false);
    await checkbox.setValue(false);
    await flushPromises();
    expect(shown()).toHaveLength(2);
    expect(checkbox.element.checked).toBe(true);
  } finally {
    panel.unmount();
  }
});

it('流式正文被更正后不重复追加，完成后忽略迟到的更正', async () => {
  const runs = useRunStore();
  runs.initWs();
  const ids = { branch_id: 'b-ast', run_id: 'dsh-task' };
  try {
    runs.syncSubscriptions([ids.branch_id]);
    await vi.waitFor(() => expect(runs.wsState).toBe('connected'));
    await new Promise((resolve) => setTimeout(resolve, 40));
    runs.applyRunSnapshot({
      ...ids,
      message_id: 'm',
      answer_version_id: 'v',
      seq: 1,
      status: 'running',
      visible_status: 'running',
      text: '预览',
      completed_version_id: null,
      pending_approval: null,
      error: null,
      model: 'example',
      effort: null,
      updated_at: 'now',
    });
    server.emitRawWsEvent({ ...ids, type: 'run.replace', seq: 2, text: '核对后' });
    server.emitRawWsEvent({ ...ids, type: 'run.delta', seq: 3, delta: '正文' });
    server.emitRawWsEvent({ ...ids, type: 'run.replace', seq: 2, text: '旧值' });
    const current = () => runs.runsById[ids.run_id];
    expect(current().text).toBe('核对后正文');
    current().status = 'completed';
    current().visible_status = 'completed';
    server.emitRawWsEvent({ ...ids, type: 'run.replace', seq: 4, text: '旧值' });
    expect(current().text).toBe('核对后正文');
  } finally {
    runs.disposeWs();
  }
});
