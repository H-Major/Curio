import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import AntigravitySettings from '@/components/modals/antigravity/AntigravitySettings.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import Composer from '@/components/workspace/Composer.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import { useBranchStore, useSettingsStore, useTreeStore } from '@/stores';

let server: MockCurioServer;
let settings: ReturnType<typeof useSettingsStore>;
const all = () => settings.harness('antigravity')!.models;
const shown = () => settings.modelsFor('antigravity');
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
  await server.api.antigravity({ action: 'program', data: { path: '/mock/bin/agy' } });
  await server.api.antigravity({
    action: 'connections',
    data: { alias: '工作', key: 'example-only' },
  });
  await settings.refreshCapabilities();
}

it('直达设置时选中 Harness，连接与模型同页可用，打开设置不检查账号或提问', async () => {
  const preview = vi.spyOn(server.api, 'previewGoogle');
  const verify = vi.spyOn(server.api, 'verifyAntigravity');
  const dialog = mount(SettingsModal, { props: { open: true, connectionTarget: 'antigravity' } });
  try {
    const body = new DOMWrapper(document.body);
    await vi.waitFor(() =>
      expect(body.find('[data-testid="antigravity-settings"]').exists()).toBe(true),
    );
    expect(body.get('nav [aria-current="page"]').text()).toBe('Antigravity');
    expect(body.get('main h2').text()).toBe('Antigravity');
    expect(body.findAll('main [data-section] > header h3').map((el) => el.text())).toEqual([
      '连接',
      '模型',
    ]);
    const icon = dialog.getComponent(AntigravitySettings).getComponent(HarnessIcon);
    expect(icon.props('harness')).toBe('antigravity');
    expect(icon.attributes('fill')).toBe('currentColor');
    expect(icon.findAll('path')).toHaveLength(1);
    expect(icon.find('path[fill], image, linearGradient').exists()).toBe(false);
    expect(body.text()).toContain('使用已有程序');
    expect(body.text()).not.toContain('一键安装 Antigravity CLI');
    expect(preview).not.toHaveBeenCalled();
    expect(verify).not.toHaveBeenCalled();
  } finally {
    dialog.unmount();
  }
});

it('Google 预览、取消、确认，添加密钥后不回显、不存入浏览器', async () => {
  const panel = mount(AntigravitySettings);
  try {
    await flushPromises();
    await button(panel, '使用已有程序').trigger('click');
    await flushPromises();
    expect(panel.text()).not.toContain('免密码');
    for (const confirm of [false, true]) {
      await button(panel, '添加连接').trigger('click');
      await panel.get('input[aria-label="Antigravity 连接名称"]').setValue('个人');
      await button(panel, 'Google 账号').trigger('click');
      await flushPromises();
      expect(panel.text()).toContain('d***o@example.test');
      expect(all()).toHaveLength(0);
      if (confirm) await panel.get('form').trigger('submit');
      else await button(panel, '取消').trigger('click');
      await flushPromises();
    }
    expect(all()).toHaveLength(2);
    expect(all()[0].billing).toBe('account');
    await button(panel, '添加连接').trigger('click');
    await panel.get('input[aria-label="Antigravity 连接名称"]').setValue('工作');
    await button(panel, 'Gemini API Key').trigger('click');
    expect(panel.text()).toContain('保存后不再显示');
    const secret = panel.get<HTMLInputElement>('input[type="password"]');
    await secret.setValue('mock-only-value');
    await panel.get('form').trigger('submit');
    await flushPromises();
    expect(secret.element.value).toBe('');
    expect(all()).toHaveLength(4);
    expect(all()[2].billing).toBe('paid');
    expect(all()[2].id).not.toBe(all()[0].id);
    expect(all()[2].native_id).toBe(all()[0].native_id);
    expect(JSON.stringify([settings.$state, localStorage, server.state])).not.toContain(
      'mock-only-value',
    );
    expect(panel.text()).not.toContain('mock-only-value');
  } finally {
    panel.unmount();
  }
});

it('无需配置 Codex 或全局默认即可切换到 Antigravity，确认模型与强度后发送原草稿', async () => {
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
    await composer.get('[data-testid="harness-option-antigravity"]').trigger('click');
    await flushPromises();
    expect(composer.text()).not.toContain('确认当前组合');
    await composer.get('[data-testid="model-picker-trigger"]').trigger('click');
    await composer.get('[data-testid="model-option-' + m.id + '"]').trigger('click');
    expect(
      composer.get('[data-testid="composer-send-button"]').attributes('disabled'),
    ).toBeDefined();
    await composer.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await composer.get('[data-testid="effort-option-low"]').trigger('click');
    await flushPromises();
    expect(branches.combo(id)).toMatchObject({
      harnessId: 'antigravity',
      model: m.id,
      effort: 'low',
    });
    expect(settings.globalSettings.first_use_confirmed).toBe(false);
    expect(branches.getDraft(id)).toBe('这是我的第一问');
    expect(composer.text()).toContain('附件读取和联网搜索暂不可用');
    expect(composer.text()).not.toContain('当前模型不支持联网搜索');
    const send = vi.spyOn(server.api, 'submitQuestion');
    await branches.submitQuestion(id);
    expect(send).toHaveBeenCalledWith(
      id,
      expect.objectContaining({ harness_id: 'antigravity', model: m.id, effort: 'low' }),
      expect.any(String),
    );
  } finally {
    composer.unmount();
  }
});

it('模型默认全选，工具需确认才验证，隐藏与默认、标题和摘要一致', async () => {
  await connect();
  const verify = vi.spyOn(server.api, 'verifyAntigravity');
  const panel = mount(AntigravitySettings);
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
      await p.get('select').setValue('antigravity');
      expect(p.text()).not.toContain(first.label);
      p.unmount();
    }
    await button(panel, '设为默认').trigger('click');
    await panel.get('select[aria-label="默认思考强度"]').setValue('high');
    await button(panel, '确认默认组合').trigger('click');
    await flushPromises();
    expect(shown()).toHaveLength(2);
    expect(settings.defaultsFor('antigravity')).toEqual({ model: first.id, effort: 'high' });
    await button(panel, '验证工具').trigger('click');
    expect(verify).not.toHaveBeenCalled();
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

it('同名模型可分别作为标题和摘要，保存档位和清空互不影响', async () => {
  await connect();
  const { candidate } = await server.api.previewGoogle();
  await server.api.antigravity({
    action: 'login/reuse',
    data: { token: candidate!.token, alias: '个人' },
  });
  await settings.refreshCapabilities();
  const [paid, fixed, personal] = all();
  expect(paid.native_id).toBe(personal.native_id);
  const title = mount(AuxiliaryModelSettings);
  const summary = mount(BranchSummarySettings);
  try {
    await title.get('[aria-label="标题 Harness"]').setValue('antigravity');
    expect(title.find('[aria-label="标题来源"]').exists()).toBe(false);
    await title.get('[data-testid="model-picker-trigger"]').trigger('click');
    await title.get('[data-testid="model-option-' + personal.id + '"]').trigger('click');
    await title.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await title.get('[data-testid="effort-option-high"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toEqual({
      harness_id: 'antigravity',
      model: personal.id,
      effort: 'high',
    });
    await summary.get('[aria-label="摘要 Harness"]').setValue('antigravity');
    await summary.get('[data-testid="model-picker-trigger"]').trigger('click');
    await summary.get('[data-testid="model-option-' + paid.id + '"]').trigger('click');
    await summary.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await summary.get('[data-testid="effort-option-low"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toEqual({
      harness_id: 'antigravity',
      model: paid.id,
      effort: 'low',
    });
    await button(title, '清空').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toBeFalsy();
    expect(settings.globalSettings.branch_summary?.model).toBe(paid.id);
    await summary.get('[data-testid="model-picker-trigger"]').trigger('click');
    await summary.get('[data-testid="model-option-' + fixed.id + '"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary?.model).toBe(fixed.id);
    expect(settings.globalSettings.branch_summary?.effort).toBeFalsy();
    await button(summary, '清空').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toBeFalsy();
  } finally {
    title.unmount();
    summary.unmount();
  }
});

it('未发布推荐包的平台保留官方安装指引与指定路径，不显示不可用的安装线路', async () => {
  const state = await server.api.antigravity({ action: 'status' });
  state.candidates = [];
  state.private_login = false;
  state.versions.recommended = {};
  state.versions.unavailable = 'VERSION_UNSUPPORTED';
  vi.spyOn(server.api, 'antigravity').mockResolvedValue(state);
  const panel = mount(AntigravitySettings);
  try {
    await flushPromises();
    expect(panel.text()).toContain('当前系统还不能一键安装');
    expect(panel.text()).toContain('指定程序');
    expect(panel.text()).not.toContain('一键安装 Antigravity CLI');
    expect(panel.text()).not.toContain('国内优先');
    expect(panel.get('a').attributes('href')).toMatch(/^https:\/\/antigravity\.google\//);
  } finally {
    panel.unmount();
  }
});

it('只有部分下载才提示继续安装，完整缓存和首次下载显示一键安装', async () => {
  const state = await server.api.antigravity({ action: 'status' });
  state.candidates = [];
  vi.spyOn(server.api, 'antigravity').mockResolvedValue(state);
  for (const downloaded of [0, 20, 100]) {
    state.versions.installation.downloaded = downloaded;
    state.versions.installation.total = 100;
    const panel = mount(AntigravitySettings);
    try {
      await flushPromises();
      const label = downloaded === 20 ? '继续安装 Antigravity CLI' : '一键安装 Antigravity CLI';
      expect(button(panel, label).attributes('disabled')).toBeUndefined();
      expect(panel.find('[aria-label="Antigravity 下载线路"]').exists()).toBe(false);
    } finally {
      panel.unmount();
    }
  }
});
