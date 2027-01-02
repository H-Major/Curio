import { h } from 'vue';
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { MockCurioServer } from '@/api/mock/mockServer';
import { mockAccount, mockHarness, mockHarnessIds } from '@/api/mock/accountHarness';
import { mockPage } from '@/api/mock/personal';
import { setTransportForTest } from '@/api/transport';
import AccountHarnessPanel from '@/components/settings/AccountHarnessPanel.vue';
import PreferenceConflict from '@/components/settings/PreferenceConflict.vue';
import { PersonalClient } from '@/api/personal';
import Composer from '@/components/workspace/Composer.vue';
import ModelCatalog from '@/components/settings/connections/ModelCatalog.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import { choices } from '@/components/settings/connections/choices';
import { useSettingsStore, useBranchStore, useTreeStore, useProjectStore } from '@/stores';
import { useAuthStore } from '@/stores/auth';
import { supportsMethod } from '@/lib/personal';
import { harnessLabel, historicalModelLabel } from '@/lib/harnessLabel';
import { clearToasts, useToasts } from '@/lib/toast';
import { deferred } from '../workspaceFixture';

let server: MockCurioServer;
const fifth = 'test-extra';
const ids = [...mockHarnessIds, fifth];
function plugin(id: string) {
  const h = mockHarness(id);
  h.models = Array.from({ length: 10 }, (_, n) => ({
    id: 'choice-' + n,
    label: '同名模型',
    connection_id: 'conn-' + n,
    connection_label: '连接 ' + n,
    available: true,
    files: null,
    supports_title: true,
    supports_summary: true,
    supports_effort: false,
    efforts: [],
  }));
  return h;
}
async function setup(list: string[], last: string | null = null) {
  const rows = list.map(plugin);
  const api = mockAccount(rows);
  api.settings.last_root_harness_id = last;
  const patch = vi.spyOn(api, 'patchPersonalSettings');
  Object.assign(server.api, api);
  const settings = useSettingsStore();
  await settings.init();
  return { rows, api, settings, patch };
}
it.each(['admin', 'demo'] as const)('AC-46 · %s 自动接入保持静默，不领取旧版提示', async (role) => {
  const auth = useAuthStore();
  if (auth.view?.state !== 'authenticated') throw new Error();
  auth.view.user.role = role;
  const visibility = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
  const claim = vi.spyOn(auth.client, 'managementRequest').mockResolvedValue(['Codex', 'OpenCode']);
  const api = mockAccount([plugin('codex')]);
  Object.assign(server.api, api);
  vi.spyOn(server.api, 'getAccountCapabilities').mockResolvedValue({
    activation_pending: true, harnesses: [plugin('codex')],
  });
  await useSettingsStore().init();
  await flushPromises();
  expect(claim).not.toHaveBeenCalled();
  visibility.mockReturnValue(false);
  document.dispatchEvent(new Event('visibilitychange'));
  await flushPromises();
  document.dispatchEvent(new Event('visibilitychange'));
  expect(claim).not.toHaveBeenCalled();
  expect(useToasts().items).toHaveLength(0);
});

enableAutoUnmount(afterEach);
beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
  const auth = useAuthStore();
  auth.view = {
    state: 'authenticated',
    entry: 'local',
    csrf_token: crypto.randomUUID(),
    user_access_enabled: false,
    user: { id: crypto.randomUUID(), role: 'admin', email: '' },
    permissions: ['workspace'],
    session: {
      id: crypto.randomUUID(),
      remember: true,
      access_expires_at: '',
      idle_expires_at: '',
      absolute_expires_at: '',
      reauth_until: '',
    },
  };
  auth.masked = false;
  server = new MockCurioServer({ persist: false });
  setTransportForTest(server);
});
afterEach(() => {
  useProjectStore().dispose();
  useSettingsStore().resetBackendCache();
  server.clearAllTimers();
  vi.restoreAllMocks();
  clearToasts();
  setTransportForTest(null);
});

describe.each(ids)('HP-01/02/04/07/12 · %s', (id) => {
  it('按声明装配设置页，当前连接无需额外读取旧端点或管理接口', async () => {
    await setup([id]);
    const { client } = useAuthStore();
    const page = { ...mockPage(id, true), key_supported: true, login_supported: true };
    const request = vi.fn();
    vi.spyOn(client, 'connections').mockImplementation(
      (name, features) => new PersonalClient(name, request, features),
    );
    vi.spyOn(client, 'personalPage').mockResolvedValue(page);
    const endpoints = vi.spyOn(client, 'endpointChoices').mockResolvedValue({ items: [] });
    const panel = mount(AccountHarnessPanel, {
      global: { plugins: [getActivePinia()!] },
      props: { harnessId: id },
    });
    await flushPromises();
    expect(panel.findAll('[data-section]').map((s) => s.attributes('data-section'))).toEqual([
      'connection', 'models',
    ]);
    const add = panel.findAll('button').some((button) => button.text() === '添加连接');
    expect(add).toBe(id !== fifth);
    if (id === fifth) {
      await panel.setProps({ keysOnly: true });
      expect(panel.findAll('[data-section]').map((s) => s.attributes('data-section'))).toEqual([
        'connection',
      ]);
      expect(panel.findAll('button').some((button) => button.text() === '添加连接')).toBe(true);
    }
    expect(panel.text()).not.toMatch(/安装与版本|全局管理|全局启用|检测本机程序/);
    expect(endpoints).not.toHaveBeenCalled();
    expect(request).not.toHaveBeenCalled();
  });
  it('独立注册，无默认时只预选工具，停用后不借用别的组合', async () => {
    const { settings, rows } = await setup([id]);
    expect(settings.newSessionHarnessId).toBe(id);
    expect(settings.defaultsFor(id)).toEqual({ model: null, effort: null });
    expect(settings.modelsFor('missing')).toEqual([]);
    expect(harnessLabel('missing')).toBe('原 Harness');
    expect(historicalModelLabel('missing', 'internal-connection-selector')).toBe('原模型');
    rows[0].display_name = '测试工具';
    rows[0].personal_enabled = false;
    await settings.refreshCapabilities();
    expect(harnessLabel(id)).toBe('测试工具');
    expect(settings.newSessionHarnessId).toBeNull();
    expect(settings.modelsFor(id, 'summary')).toHaveLength(0);
  });
  it('取消勾选只影响问答，标题和总结仍可从所有连接选择，默认模型仍受保护', async () => {
    const { settings, rows, api } = await setup([id]);
    const ref = { harness_id: id, model: 'choice-2', effort: null };
    expect(settings.modelsFor(id)).toHaveLength(10);
    await settings.savePreferences({ title_config: ref, branch_summary: ref });
    const menu = mount(ModelCatalog, {
      props: {
        harnessId: id,
        models: settings.modelsFor(id, 'manage'),
        reader: false,
        busy: false,
        paused: false,
      },
    });
    expect(menu.text()).toContain('长对话自动总结');
    await menu.findAll('input[type=checkbox]')[2].setValue(false);
    await flushPromises();
    expect(settings.modelsFor(id)).toHaveLength(9);
    expect(settings.modelsFor(id, 'title')).toHaveLength(10);
    expect(settings.modelsFor(id, 'summary')).toHaveLength(10);
    expect(api.settings.title_config).toEqual(ref);
    expect(api.settings.branch_summary).toEqual(ref);
    for (const picker of [mount(AuxiliaryModelSettings), mount(BranchSummarySettings)]) {
      await picker.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(picker.get('[data-testid="model-option-choice-2"]').text()).not.toContain('隐藏');
      const option = picker.get('[data-testid="model-option-choice-3"]');
      expect(option.text()).toBe('同名模型');
      expect(option.element.closest('[role="group"]')?.getAttribute('aria-label')).toBe('连接 3');
    }
    rows[0].models.push({
      ...rows[0].models[0],
      id: 'choice-new',
      supports_title: false,
      supports_summary: false,
    });
    await settings.refreshCapabilities();
    expect(settings.modelsFor(id, 'manage')).toHaveLength(11);
    expect(settings.modelsFor(id)).toHaveLength(10);
    expect(settings.modelsFor(id, 'title')).toHaveLength(10);
    expect(settings.modelsFor(id, 'summary')).toHaveLength(10);
    expect(settings.needsFirstUseConfirmation).toBe(true);
    await settings.savePreferences({
      harness_preferences: { [id]: { default: { model: 'choice-2', effort: null } } },
    });
    expect(settings.modelsFor(id)).toHaveLength(11);
    await expect(
      settings.savePreferences({ harness_preferences: { [id]: { hidden_models: ['choice-2'] } } }),
    ).rejects.toMatchObject({ code: 'MODEL_VISIBILITY_CONFLICT' });
    expect(settings.modelsFor(id)).toHaveLength(11);
  });
  it('个人首次确认只提交一次并保存默认，冲突重读且不自动覆盖', async () => {
    const { settings, api, patch } = await setup([id]);
    await settings.confirmChoice(id, 'choice-1', null);
    await settings.confirmChoice(id, 'choice-2', null);
    expect(patch).toHaveBeenCalledTimes(1);
    expect(patch).toHaveBeenCalledWith(
      {
        confirm_selection: { harness_id: id, model: 'choice-1', effort: null },
        harness_preferences: { [id]: { default: { model: 'choice-1', effort: null } } },
      },
      1,
    );
    expect(settings.defaultsFor(id)).toEqual({ model: 'choice-1', effort: null });
    api.settings.settings_revision++;
    api.settings.search_enabled = false;
    await expect(settings.savePreferences({ response_verbosity: 'detailed' })).rejects.toThrow(
      '确认后再保存',
    );
    expect(patch).toHaveBeenCalledTimes(2);
    expect(settings.globalSettings.search_enabled).toBe(false);
    expect(settings.globalSettings.response_verbosity).toBe('default');
    expect(settings.accountSettings?.settings_revision).toBe(api.settings.settings_revision);
  });
  it('首次确认保留 default 原值，隐藏或停用的模型从可选项移除', async () => {
    const { rows, settings, patch } = await setup([id]);
    const choice = { harnessId: id, model: 'choice-1', effort: 'default' };
    rows[0].models[1].supports_effort = true;
    rows[0].models[1].efforts = [{ value: 'default', label: '默认' }];
    await settings.refreshCapabilities();
    await settings.confirmChoice(id, choice.model, choice.effort);
    expect(patch).toHaveBeenCalledWith(
      {
        confirm_selection: { harness_id: id, model: choice.model, effort: 'default' },
        harness_preferences: { [id]: { default: { model: choice.model, effort: 'default' } } },
      },
      1,
    );
    expect(settings.defaultsFor(id)).toEqual({ model: choice.model, effort: 'default' });
    expect(settings.modelsFor(id).find((model) => model.id === 'choice-0')?.efforts).toEqual([]);
    await settings.savePreferences({
      harness_preferences: { [id]: { default: null, hidden_models: [choice.model] } },
    });
    expect(settings.modelsFor(id).map((model) => model.id)).not.toContain(choice.model);
    rows[0].personal_enabled = false;
    await settings.refreshCapabilities();
    expect(settings.modelsFor(id)).toEqual([]);
  });
  it('只展示授权且声明的表单，未知动作不出现', () => {
    const { features } = plugin(id);
    const page = {
      ...mockPage(id, true),
      key_supported: true,
      login_supported: true,
      providers: { one: '供应商' },
    };
    const login = choices(id, page, undefined, features);
    const keys = choices(id, page, undefined, features, true);
    expect(login.length + keys.length).toBeGreaterThan(0);
    expect([...login, ...keys].every((item) => supportsMethod(features, item.kind))).toBe(true);
    if (id === fifth) {
      expect(login).toEqual([]);
      expect(keys.map((item) => item.kind)).toEqual(['api_key']);
    }
    for (const keysOnly of [false, true]) {
      expect(choices(id, page, undefined, { ...features, methods: ['unknown'] }, keysOnly)).toEqual([]);
      expect(
        choices(id, { ...page, key_supported: false, login_supported: false }, undefined, features, keysOnly),
      ).toEqual([]);
    }
  });
});

it('HP-01/05 待选时文字不丢、发送和附件都定位选择器，不新建或上传', async () => {
  const { settings, rows } = await setup(ids);
  expect(settings.newSessionHarnessId).toBeNull();
  const open = vi.spyOn(useBranchStore(), 'beginSession');
  const reserve = vi.spyOn(server.api, 'reserveDraftUpload');
  const view = mount(Composer, {
    attachTo: document.body,
    props: { branchId: '', homeProjectId: 'home' },
  });
  expect(view.get('[data-testid=composer-harness]').text()).toBe('请选择模型');
  await view.get('textarea').setValue('未发出的问题');
  await view.get('[data-testid=composer-send-button]').trigger('click');
  await flushPromises();
  const capsule = view.get('[data-testid=composer-harness]');
  expect(capsule.attributes('aria-expanded')).toBe('true');
  await capsule.trigger('click');
  await view.get('[data-testid=composer-toggle]').trigger('click');
  await flushPromises();
  document.querySelector<HTMLButtonElement>('[data-testid=composer-attach-button]')!.click();
  await flushPromises();
  expect(view.get('[data-testid=composer-harness]').attributes('aria-expanded')).toBe('true');
  expect(view.get('textarea').element.value).toBe('未发出的问题');
  expect(open).not.toHaveBeenCalled();
  expect(reserve).not.toHaveBeenCalled();
  rows.reverse();
  await settings.refreshCapabilities();
  expect(settings.newSessionHarnessId).toBeNull();
  expect(settings.configuredHarnessIds).toEqual([...ids].reverse());
  rows.length = 0;
  await settings.refreshCapabilities();
  expect(view.text()).toContain('还没有可用的 Harness');
});
it('HP-05 新会话按目标项目恢复最近工具和每个工具的组合', async () => {
  const { settings } = await setup([fifth, 'codex'], 'codex');
  const projects = useProjectStore();
  await projects.refresh();
  const base = projects.projects[0];
  const fixed = { model: 'choice-2', effort: null };
  const high = { model: 'choice-3', effort: 'high' };
  projects.projects = [
    { ...base, id: 'a', question_choices: { last_harness_id: fifth, by_harness: { [fifth]: fixed, codex: high } } },
    { ...base, id: 'b', development: { id: 'binding', environment: 'host', path: '/project' },
      question_choices: { last_harness_id: 'codex', by_harness: { codex: fixed } } },
  ];
  projects.currentId = 'b';
  expect(settings.sessionHarness('a')).toBe(fifth);
  expect(settings.newSessionCombo('codex', 'a')).toEqual(high);
  expect(settings.newSessionHarnessId).toBe('codex');
  expect(settings.newSessionCombo('codex')).toEqual(fixed);
  projects.currentId = 'a';
  expect(settings.newSessionCombo(fifth)).toEqual(fixed);
  expect(settings.sessionHarness('chats')).toBe('codex');
});
it('HP-05 首页刷新后可直接沿用上次首问组合，隐藏后不改投默认模型', async () => {
  const { api, rows, settings } = await setup([fifth, 'codex'], fifth);
  rows[0].models[2].supports_effort = true;
  rows[0].models[2].efforts = [{ value: 'high', label: '高' }];
  const combo = { model: 'choice-2', effort: 'high' };
  api.settings.first_use_confirmed = true;
  api.settings.last_root_combo = combo;
  api.settings.settings_revision++;
  await settings.init();
  const open = vi.spyOn(useBranchStore(), 'beginSession').mockResolvedValue();
  const view = mount(Composer, { props: { branchId: '', homeProjectId: 'home' } });
  await view.get('[data-testid=composer-toggle]').trigger('click');
  await flushPromises();
  expect(document.querySelector<HTMLButtonElement>('[data-testid=composer-attach-button]')!.disabled).toBe(true);
  await view.get('[data-testid=composer-toggle]').trigger('click');
  await view.get('textarea').setValue('直接发送');
  await view.get('[data-testid=composer-send-button]').trigger('click');
  expect(open).toHaveBeenCalledWith(
    'home',
    fifth,
    false,
    expect.objectContaining({ choice: { harnessId: fifth, ...combo } }),
  );
  await settings.savePreferences({
    harness_preferences: {
      [fifth]: { hidden_models: [combo.model] },
    },
  });
  await view.get('[data-testid=composer-send-button]').trigger('click');
  expect(open).toHaveBeenCalledTimes(2);
  expect(open.mock.calls[1][3]?.choice).toEqual({ harnessId: fifth, ...combo });
});
it('HP-05 首页切换 Harness 恢复各自的模型与强度，清空后不再预选旧首问组合', async () => {
  const { api, rows, settings } = await setup([fifth, 'codex'], fifth);
  const latest = { model: 'choice-2', effort: 'high' };
  const fixed = { model: 'other-51', effort: null };
  Object.assign(rows[0].models[2], {
    supports_effort: true,
    efforts: [{ value: 'high', label: '高' }],
  });
  // The user switches before the remembered model's catalog page arrives.
  const other = rows[1].models[0];
  rows[1].models = Array.from({ length: 52 }, (_, i) => ({ ...other, id: 'other-' + i }));
  const page = deferred<void>();
  vi.spyOn(server.api, 'queryModels').mockImplementation(async (id, query) => {
    await page.promise;
    return api.queryModels(id, query);
  });
  api.settings.last_root_combo = { model: 'choice-2', effort: 'low' };
  api.settings.harness_preferences[fifth].default = latest;
  api.settings.harness_preferences.codex.default = fixed;
  api.settings.settings_revision++;
  await settings.init();
  expect(settings.newSessionCombo(fifth)).toEqual(latest);
  const view = mount(Composer, {
    attachTo: document.body,
    props: { branchId: '', homeProjectId: 'home' },
  });
  await view.get('textarea').setValue('保留草稿');
  await view.get('[data-testid=composer-harness]').trigger('click');
  await flushPromises();
  for (const [id, choice] of [['codex', fixed], [fifth, latest]] as const) {
    document.querySelector<HTMLButtonElement>('[data-testid=harness-picker-trigger]')!.click();
    await flushPromises();
    document.querySelector<HTMLButtonElement>(`[data-testid="harness-option-${id}"]`)!.click();
    if (id === 'codex') page.resolve();
    await flushPromises();
    expect(useBranchStore().homeDrafts.home.choice).toEqual({ harnessId: id, ...choice });
    expect(api.settings.last_root_harness_id).toBe(id);
  }
  expect(view.get('textarea').element.value).toBe('保留草稿');
  await settings.savePreferences({ harness_preferences: { [fifth]: { default: null } } });
  expect(settings.newSessionCombo(fifth).model).toBeNull();
  expect(settings.newSessionCombo('codex')).toEqual(fixed);
});
it('HP-05 上次工具已被移除时保留旧 ID，唯一可用项不会覆盖它', async () => {
  const { settings } = await setup([fifth], 'gone');
  expect(settings.newSessionHarnessId).toBe('gone');
  const view = mount(Composer, { props: { branchId: '', homeProjectId: 'home' } });
  expect(view.text()).toContain('原 Harness 暂不可用');
  expect(view.text()).toContain('换个 Harness');
});
it('HP-05 待选根明确提交 null，复用不覆盖选择或稿件', async () => {
  await setup(ids);
  const tree = useTreeStore();
  await tree.fetchTrees();
  const pid = useProjectStore().currentId;
  const first = await tree.openSession(pid, null);
  expect(first.root_branch.harness_id).toBeNull();
  const branch = useBranchStore();
  await branch.loadBranch(first.root_branch.id);
  expect(branch.combo(first.root_branch.id).model).toBeNull();
  const second = await tree.openSession(pid, ids[0]);
  expect(second.reused).toBe(true);
  expect(second.root_branch.id).toBe(first.root_branch.id);
  expect(second.root_branch.harness_id).toBeNull();
});

it('HP-02 并发修改展示范围后核对再保存，其他设备隐藏的模型仍然隐藏', async () => {
  const { settings, api, patch } = await setup([fifth]);
  api.settings.settings_revision++;
  api.settings.harness_preferences[fifth].hidden_models = ['choice-0'];
  await expect(
    settings.savePreferences({ harness_preferences: { [fifth]: { hidden_models: ['choice-1'] } } }),
  ).rejects.toThrow('确认后再保存');
  expect(settings.preferenceConflict).toBeDefined();
  const review = mount(PreferenceConflict, { attachTo: document.body });
  await flushPromises();
  expect(document.body.textContent).toContain('隐藏模型：test-extra · 连接 1 · 同名模型');
  expect(patch).toHaveBeenCalledTimes(1);
  await settings.retryPreferences();
  expect(patch).toHaveBeenCalledTimes(2);
  expect(api.settings.harness_preferences[fifth].hidden_models).toEqual(['choice-0', 'choice-1']);
  expect(settings.preferenceConflict).toBeUndefined();
  review.unmount();
});

it('HP-04 · 按连接批量取消勾选先补齐分页，读取失败不提交半份选择', async () => {
  const row = plugin('antigravity');
  const [primary, other] = row.models;
  row.models = Array.from({ length: 52 }, (_, i) => ({
    ...(i % 2 ? other : primary),
    id: 'choice-' + i,
  }));
  const api = mockAccount([row]);
  Object.assign(server.api, api);
  const settings = useSettingsStore();
  await settings.init();
  const patch = vi.spyOn(server.api, 'patchPersonalSettings');
  vi.spyOn(server.api, 'queryModels').mockRejectedValueOnce(new Error('offline'));
  const view = mount({
    render: () => h(ModelCatalog, {
      harnessId: row.harness_id,
      models: settings.modelsFor(row.harness_id, 'manage'),
      reader: false,
      busy: false,
      paused: false,
    }),
  });
  async function hideGroup() {
    const group = view.get('[data-model-group]');
    await group.get('[aria-haspopup="menu"]').trigger('click');
    await group.get('[role="menuitem"]').trigger('click');
    await flushPromises();
  }
  await hideGroup();
  expect(patch).not.toHaveBeenCalled();
  await hideGroup();
  expect(patch).toHaveBeenCalledTimes(1);
  expect(settings.modelsFor(row.harness_id).map((m) => m.id)).toEqual(
    row.models.filter((m) => m.connection_id === other.connection_id).map((m) => m.id),
  );
});

it('AC-37 · 新插件分批取回当前和辅助选择，未确认模型只能主动选择', async () => {
  const row = plugin(fifth);
  const example = row.models[0];
  row.models = Array.from({ length: 120 }, (_, i) => ({
    ...example,
    id: 'opaque-' + i,
    label: '团队模型 ' + i,
    catalog_status: i === 108 ? 'unconfirmed' : 'listed',
  }));
  const api = mockAccount([row]);
  api.settings.last_root_harness_id = fifth;
  api.settings.last_root_combo = { model: 'opaque-108', effort: null };
  api.settings.title_config = { harness_id: fifth, model: 'opaque-110', effort: null };
  Object.assign(server.api, api);
  const settings = useSettingsStore();
  await settings.init();
  await flushPromises();
  expect(settings.modelsFor(fifth, 'title').some((m) => m.id === 'opaque-110')).toBe(true);
  expect(settings.newSessionCombo(fifth)).toEqual({ model: 'opaque-108', effort: null });
  expect(settings.modelsFor(fifth).find((m) => m.id === 'opaque-108')?.label).toContain('未确认');
  const first = settings.harness(fifth)!;
  expect(first.models.length).toBeLessThan(120);
  const result = await settings.queryModels(fifth, { q: '团队模型 119' });
  expect(result?.models.map((m) => m.id)).toEqual(['opaque-119']);
  await settings.queryModels(fifth, { cursor: first.catalog!.next_cursor! });
  expect(settings.modelsFor(fifth).some((m) => m.id === 'opaque-50')).toBe(true);
  row.models[0].label = '最新名称';
  await settings.refreshCapabilities();
  expect(settings.modelsFor(fifth)[0].label).toBe('最新名称');
  expect(settings.modelsFor(fifth).some((m) => m.id === 'opaque-119')).toBe(true);
});
