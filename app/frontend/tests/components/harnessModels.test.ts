import { mockPage } from '@/api/mock/personal';
import type { KeyPage } from '@/types/apiKeys';
import { ApiError } from '@/api/errors';
import { workspacePinia } from '../workspaceAccount';
import { deferred } from '../workspaceFixture';
import { getActivePinia, setActivePinia } from 'pinia';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useProjectStore } from '@/stores/project';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, expect, it, vi, onTestFinished as afterTest } from 'vitest';
import { mockAccount, mockHarness } from '@/api/mock/accountHarness';
import BackgroundModelControls from '@/components/modals/BackgroundModelControls.vue';
import FirstUsePage from '@/components/views/FirstUsePage.vue';
import SessionImportDialog from '@/components/development/SessionImportDialog.vue';
import { clearToasts, useToasts } from '@/lib/toast';
import ModelCatalog from '@/components/settings/connections/ModelCatalog.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { useAuthStore, type SpeechModel } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import type { ModelCapability } from '@/types/api';

enableAutoUnmount(afterEach);
beforeEach(() => setActivePinia(workspacePinia()));
afterEach(() => vi.restoreAllMocks());

function catalog(harnessId: string, models: ModelCapability[]) {
  const settings = useSettingsStore();
  const harness = mockHarness(harnessId);
  settings.accountCapabilities = { harnesses: [harness] };
  const api = mockAccount([harness]);
  api.settings.harness_preferences[harnessId].hidden_models.push('two');
  settings.accountSettings = structuredClone(api.settings);
  const patch = vi.spyOn(settings, 'savePreferences').mockImplementation(async (change) => {
    settings.accountSettings = await api.patchPersonalSettings(
      change,
      api.settings.settings_revision,
    );
  });
  const panel = mount(ModelCatalog, {
    props: {
      harnessId,
      models,
      paused: false,
      busy: false,
      reader: false,
      editEfforts: harness.features.edit_efforts ? vi.fn() : undefined,
    },
  });
  const filter = panel.get('[aria-label="按显示状态筛选"]');
  const search = panel.get('input[type=search]');
  const checkboxes = () => panel.findAll<HTMLInputElement>('input[type=checkbox]');
  const click = (text: string) =>
    panel
      .findAll('button')
      .find((b) => b.text() === text)!
      .trigger('click');
  return { panel, filter, search, checkboxes, click, patch };
}

const missingProgram = {
  readiness: 'not_selected',
  install: { action_id: 'recommended' },
  installation: { stage: 'idle' },
};

const first: ModelCapability = {
  id: 'one',
  label: 'Model A',
  native_id: 'Model A',
  connection_id: 'one',
  connection_label: '主连接',
  source: 'google',
  available: true,
  supports_effort: false,
  efforts: [],
};
const second: ModelCapability = {
  ...first,
  id: 'two',
  native_id: 'native-beta',
  connection_id: 'two',
  connection_label: '备用连接',
  source: 'gemini_key',
};

it('首次检测逐项显示结果，完成后沿用连接名和模型选择', async ({ onTestFinished }) => {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const settings = useSettingsStore();
  const codex = mockHarness('codex');
  const open = mockHarness('opencode');
  const offline = {
    ...mockHarness('antigravity'),
    available: false,
    global_enabled: false,
    program_detected: true,
    connection_labels: ['已失效的连接'],
  };
  vi.spyOn(useAuthStore().client, 'managementRequest').mockResolvedValue(missingProgram);
  const missing = { ...mockHarness('dsh'), available: false, program_detected: false };
  const base = { ...first, files: null, supports_title: true, supports_summary: true };
  codex.models = [base];
  const model = { ...base, source: 'provider' as const, connection_label: '公司 · 1' };
  open.models = [
    { ...model, label: '星云（预览）（公司 · 1）' },
    {
      ...model,
      id: 'two',
      connection_id: 'two',
      connection_label: '个人',
      label: '星云（预览）（个人）',
    },
    { ...model, id: 'three', label: '月亮（公司 · 1）', catalog_status: 'unconfirmed' },
  ];
  const harnesses = [codex, open, offline, missing];
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  const refresh = vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({
    harnesses: [
      codex,
      { ...open, discovery_pending: true, discovery_attempt: 4, discovery_limit: 5 },
      offline,
      missing,
    ],
  });
  const confirm = vi.spyOn(settings, 'confirmChoice').mockResolvedValue();
  const page = mount(FirstUsePage);
  await flushPromises();

  const rows = page.get('[aria-label="各 Harness 检测进度"]').findAll('li');
  expect(rows.map((row) => row.get('p').text())).toEqual([
    '已完成',
    '正在复查连接（4/5）',
    '无连接',
    '未安装',
  ]);
  expect(page.get('[role="status"]').text()).toBe('正在检测 Harness 和连接');
  expect(page.text()).not.toContain('网络异常');
  expect(rows.map((row) => row.find('.scan-track').exists())).toEqual([false, true, false, false]);
  await vi.advanceTimersByTimeAsync(30_000);
  expect(page.find('[aria-label="选择模型"]').exists()).toBe(false);
  expect(rows[1].find('.scan-track').exists()).toBe(true);

  refresh.mockResolvedValue({ harnesses });
  await vi.advanceTimersByTimeAsync(1500);
  expect(page.find('[aria-label="各 Harness 检测进度"]').exists()).toBe(false);
  expect(page.get('[aria-label="选择 Codex"]').element.closest('li')?.textContent).toContain(
    '主连接',
  );
  const unavailable = page.findAll('li').filter((row) => !row.find('[aria-pressed]').exists());
  expect(unavailable.map((row) => row.get('p').text())).toEqual(['无有效连接', '未安装']);
  expect(page.text()).not.toContain('已失效的连接');
  expect(page.find('[aria-label="选择 Harness"]').exists()).toBe(false);
  const codexCard = page.get('[aria-label="选择 Codex"]');
  const openCard = page.get('[aria-label="选择 OpenCode"]');
  expect(codexCard.attributes('aria-pressed')).toBe('true');
  await openCard.trigger('click');
  expect(codexCard.attributes('aria-pressed')).toBe('false');
  expect(openCard.attributes('aria-pressed')).toBe('true');

  const picker = page.get('[aria-label="选择模型"]');
  await picker.trigger('click');
  const groups = page.findAll('[role="menu"] [role="group"]');
  expect(groups.map((item) => item.attributes('aria-label'))).toEqual(['公司 · 1', '个人']);
  expect(groups[0].findAll('button').map((item) => item.text())).toEqual([
    '星云（预览）',
    '月亮（未确认）',
  ]);
  const other = groups[1].get('button');
  expect(other.text()).toBe('星云（预览）');
  await other.trigger('click');
  expect(picker.text()).toBe('星云（预览）');
  const auth = useAuthStore();
  refresh.mockClear();
  auth.masked = true;
  await flushPromises();
  auth.masked = false;
  await flushPromises();
  expect(refresh).not.toHaveBeenCalled();
  expect(openCard.attributes('aria-pressed')).toBe('true');
  expect(page.find('[aria-label="各 Harness 检测进度"]').exists()).toBe(false);
  await page
    .findAll('button')
    .find((item) => item.text().includes('开始聊天'))!
    .trigger('click');
  expect(confirm).toHaveBeenCalledWith('opencode', 'two', null);
});

it('首次检测允许先用就绪的连接，后台复查结束后保留选择', async ({ onTestFinished }) => {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const settings = useSettingsStore();
  const agy = mockHarness('antigravity');
  const codex = mockHarness('codex');
  const open = mockHarness('opencode');
  const model = { ...first, files: null, supports_title: true, supports_summary: true };
  codex.models = [model];
  open.models = [{ ...model, source: 'provider', id: 'other' }];
  agy.models = [model];
  const harnesses = [codex, open, agy];
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  const refresh = vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({
    progressive_discovery: true,
    harnesses: [
      codex,
      open,
      { ...agy, available: false, discovery_pending: true, discovery_attempt: 2, discovery_limit: 5 },
    ],
  });
  const page = mount(FirstUsePage);
  await flushPromises();
  expect(page.text()).toContain('正在复查连接（2/5）');
  expect(page.find('[aria-label="选择 Antigravity"]').exists()).toBe(false);
  await page.get('[aria-label="选择 OpenCode"]').trigger('click');
  const start = page.findAll('button').find((b) => b.text().includes('开始聊天'))!;
  expect(start.element.disabled).toBe(false);
  refresh.mockResolvedValue({ harnesses, progressive_discovery: true });
  await vi.advanceTimersByTimeAsync(1500);
  expect(page.find('[aria-label="选择 Antigravity"]').exists()).toBe(true);
  expect(page.get('[aria-label="选择 OpenCode"]').attributes('aria-pressed')).toBe('true');
  await vi.advanceTimersByTimeAsync(3000);
  expect(refresh).toHaveBeenCalledTimes(2);
});

it('首次一键安装期间可开始聊天，完成后刷新连接并保留原选择', async ({ onTestFinished }) => {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const settings = useSettingsStore();
  const codex = { ...mockHarness('codex'), available: false, program_detected: false };
  const open = mockHarness('opencode');
  open.models = [
    { ...first, source: 'provider', files: null, supports_title: true, supports_summary: true },
  ];
  const harnesses = [codex, open];
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  const refresh = vi
    .spyOn(settings, 'refreshCapabilities')
    .mockResolvedValue({ harnesses, progressive_discovery: true });
  const confirm = vi.spyOn(settings, 'confirmChoice').mockResolvedValue();
  const download = {
    readiness: 'busy',
    installation: { stage: 'downloading', target: 'cli', downloaded: 12, total: 30 },
  };
  const request = vi
    .spyOn(useAuthStore().client, 'managementRequest')
    .mockResolvedValueOnce(missingProgram)
    .mockResolvedValue(download);
  const page = mount(FirstUsePage);
  await flushPromises();
  await page.get('[aria-label="一键安装 Codex"]').trigger('click');
  await flushPromises();
  expect(request).toHaveBeenCalledWith('harness.manage', '/connection/codex/install', {
    method: 'POST',
    body: {},
  });
  expect(page.get('progress').element.value).toBe(0.4);
  await page
    .findAll('button')
    .find((b) => b.text().includes('开始聊天'))!
    .trigger('click');
  expect(confirm).toHaveBeenCalledWith('opencode', 'one', null);
  request.mockResolvedValue({ readiness: 'ready', installation: { stage: 'completed' } });
  refresh.mockResolvedValue({ harnesses: [{ ...codex, program_detected: true }, open] });
  await vi.advanceTimersByTimeAsync(1500);
  expect(page.find('progress').exists()).toBe(false);
  expect(page.text()).toContain('无有效连接');
  expect(page.get('[aria-label="选择 OpenCode"]').attributes('aria-pressed')).toBe('true');
  expect(request.mock.calls.filter(([, path]) => path.endsWith('/install'))).toHaveLength(1);
});

it('首次安装回执丢失时只读取后台进度，离开引导后停止轮询', async ({ onTestFinished }) => {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const settings = useSettingsStore();
  const harnesses = [{ ...mockHarness('codex'), available: false, program_detected: false }];
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({ harnesses });
  const request = vi
    .spyOn(useAuthStore().client, 'managementRequest')
    .mockResolvedValueOnce({ ...missingProgram, install: null, latest_install: true })
    .mockRejectedValueOnce(new Error('lost receipt'))
    .mockResolvedValue({ readiness: 'busy', installation: { stage: 'preparing', target: 'cli' } });
  const page = mount(FirstUsePage);
  await flushPromises();
  await page.get('[aria-label="一键安装 Codex"]').trigger('click');
  await flushPromises();
  expect(request.mock.calls[1][2]?.body).toEqual({ channel: 'latest' });
  expect(page.find('progress').exists()).toBe(true);
  expect(page.find('[aria-label="一键安装 Codex"]').exists()).toBe(false);
  page.unmount();
  await vi.advanceTimersByTimeAsync(3000);
  expect(request.mock.calls.map(([, path]) => path.split('/').pop())).toEqual([
    'versions',
    'install',
    'versions',
  ]);
});

it('首次检测区分扫描为空、无法确认、认证失败和配置读取失败', async () => {
  const settings = useSettingsStore();
  const harnesses = [
    { ...mockHarness('codex'), reason: 'NATIVE_UNCONFIRMED' },
    { ...mockHarness('opencode'), reason: 'NATIVE_EMPTY' },
    { ...mockHarness('antigravity'), reason: 'NATIVE_AUTH_REQUIRED' },
    { ...mockHarness('dsh'), reason: 'NATIVE_SCAN_INCOMPLETE' },
  ].map((h) => ({ ...h, available: false, program_detected: true }));
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({ harnesses });
  const page = mount(FirstUsePage);
  await flushPromises();
  expect(page.findAll('li p').map((row) => row.text())).toEqual([
    '已发现连接，暂时无法验证',
    '未发现本机连接',
    '连接认证失败，请检查登录或密钥',
    '本机配置未能完整读取',
  ]);
});

it('首次检测无可用项时只提供 API Key 引导，不允许跳过或保存空选择', async () => {
  const settings = useSettingsStore();
  const harnesses = [
    { ...mockHarness('codex'), available: false, program_detected: false },
    {
      ...mockHarness('opencode'),
      available: false,
      program_detected: true,
      reason: 'PROGRAM_NOT_READY',
    },
    {
      ...mockHarness('dsh'),
      available: false,
      program_detected: true,
      reason: 'NATIVE_NETWORK_UNAVAILABLE',
    },
  ];
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({ harnesses });
  vi.spyOn(useAuthStore().client, 'managementRequest').mockResolvedValue(missingProgram);
  const confirm = vi.spyOn(settings, 'confirmChoice');
  const page = mount(FirstUsePage);
  await flushPromises();
  expect(page.findAll('li button').map((b) => b.attributes('aria-label'))).toEqual([
    '一键安装 Codex',
  ]);
  expect(page.text()).toContain('已检测到程序，接入失败');
  expect(page.text()).toContain('已发现连接，网络异常，暂时无法验证');
  expect(page.text()).not.toContain('进入工作区');
  expect(page.text()).toContain('使用 API Key');
  expect(confirm).not.toHaveBeenCalled();
});

it('首次引导仅恢复已发现且关闭的工具，未安装的继续等待用户选择', async () => {
  const settings = useSettingsStore();
  const { client } = useAuthStore();
  const harnesses = ['opencode', 'dsh'].map((id) => ({
    ...mockHarness(id),
    program_detected: id === 'opencode',
    available: false,
    personal_enabled: false,
    reason: 'PERSONAL_DISABLED',
  }));
  settings.accountSettings = mockAccount(harnesses).settings;
  settings.accountCapabilities = { harnesses };
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({ harnesses });
  vi.spyOn(client, 'managementRequest').mockResolvedValue(missingProgram);
  const before = mockPage('opencode', false);
  vi.spyOn(client, 'personalPage').mockResolvedValue(before);
  const enable = vi
    .spyOn(client, 'setPersonalEnabled')
    .mockResolvedValue(mockPage('opencode', true));
  mount(FirstUsePage);
  await flushPromises();
  expect(enable).toHaveBeenCalledExactlyOnceWith('opencode', before.revision, true);
});

async function firstKey(installed: string[], setup?: (keys: KeyPage) => void) {
  const settings = useSettingsStore();
  const { client } = useAuthStore();
  const harnesses = ['codex', 'opencode', 'dsh'].map((id) => ({
    ...mockHarness(id),
    available: false,
    program_detected: installed.includes(id),
  }));
  const keys: KeyPage = {
    providers: [
      {
        id: 'deepseek',
        name: 'DeepSeek',
        url: 'https://deepseek.invalid',
        targets: ['opencode', 'dsh'],
      },
      {
        id: 'openai',
        name: 'OpenAI',
        url: 'https://openai.invalid',
        targets: ['codex', 'opencode', 'dsh'],
      },
    ],
    harnesses: Object.fromEntries(
      harnesses.map((h) => [
        h.harness_id,
        { revision: 1, entries: [], reason: h.program_detected ? null : 'disabled' },
      ]),
    ),
  };
  setup?.(keys);
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  vi.spyOn(settings, 'refreshCapabilities').mockImplementation(async () => {
    settings.accountCapabilities = structuredClone({ harnesses });
    return { harnesses };
  });
  const confirm = vi.spyOn(settings, 'confirmChoice').mockResolvedValue();
  vi.spyOn(client, 'apiKeys').mockImplementation(async () => structuredClone(keys));
  const program = vi.spyOn(client, 'managementRequest').mockResolvedValue(missingProgram);
  const save = vi.spyOn(client, 'changeApiKey').mockImplementation(async (h) => {
    const target = harnesses.find((row) => row.harness_id === h)!;
    target.available = true;
    target.models = [{ ...first, files: null, supports_title: true, supports_summary: true }];
    return keys.harnesses[h];
  });
  const page = mount(FirstUsePage);
  await flushPromises();
  const click = async (label: string) => {
    await page
      .findAll('button')
      .find((b) => b.text().includes(label))!
      .trigger('click');
    await flushPromises();
  };
  await click('使用 API Key');
  const picker = '[aria-label="选择供应商"]';
  async function choose(index: number) {
    await page.get(picker).trigger('click');
    await page.findAll('[role=menuitem]')[index].trigger('click');
    await flushPromises();
  }
  return { page, keys, program, save, confirm, harnesses, click, choose, picker };
}

it('首次 Key 安装期间锁定供应商但允许输入，安装后保留手动取消项并只配置所选工具', async ({
  onTestFinished,
}) => {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const { page, keys, program, save, confirm, harnesses, click, choose, picker } = await firstKey([
    'opencode',
  ]);
  await choose(0);
  expect(page.find('[aria-label="一键安装 Codex"]').exists()).toBe(false);
  const open = page.get('[aria-label="OpenCode"]');
  expect(open.attributes('aria-pressed')).toBe('true');
  await open.trigger('click');
  program.mockResolvedValue({
    readiness: 'busy',
    installation: { stage: 'preparing', target: 'cli' },
  });
  await click('一键安装');
  expect(page.get(picker).attributes('disabled')).toBeDefined();
  const key = page.get('#first-key');
  expect(key.attributes('disabled')).toBeUndefined();
  const sample = crypto.randomUUID();
  await key.setValue(sample);
  expect(page.get('[type=submit]').attributes('disabled')).toBeDefined();
  keys.harnesses.dsh.reason = null;
  harnesses[2].program_detected = true;
  program.mockResolvedValue({ readiness: 'ready', installation: { stage: 'completed' } });
  await vi.advanceTimersByTimeAsync(1500);
  await flushPromises();
  expect(page.get(picker).attributes('disabled')).toBeUndefined();
  expect(open.attributes('aria-pressed')).toBe('false');
  expect(page.get('[aria-label="DeepSeek Harness"]').attributes('aria-pressed')).toBe('true');
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(save).toHaveBeenCalledExactlyOnceWith('dsh', 1, { provider: 'deepseek', key: sample });
  expect(confirm).not.toHaveBeenCalled();
  await click('开始聊天');
  expect(confirm).toHaveBeenCalledWith('dsh', 'one', null);
});

it('未安装任何工具时只在欢迎页和兼容供应商下推荐 OpenCode', async () => {
  const { page, choose } = await firstKey([], (keys) => {
    keys.providers[1].targets = ['codex'];
  });
  const recommended = () => page.findAll('h3').filter((row) => row.text().includes('推荐'));
  await choose(0);
  expect(recommended()).toHaveLength(1);
  expect(recommended()[0].text()).toContain('OpenCode');
  await choose(1);
  expect(recommended()).toHaveLength(0);
  await page.get('[aria-label="返回欢迎页"]').trigger('click');
  await flushPromises();
  expect(recommended()).toHaveLength(1);
  expect(recommended()[0].text()).toContain('OpenCode');
});

it('首次 Key 没有兼容程序时提示安装，切换供应商丢弃原 Key', async () => {
  const { page, choose } = await firstKey(['codex']);
  await choose(0);
  expect(page.text()).toContain('至少安装');
  expect(page.text()).not.toContain('推荐');
  await page.get('#first-key').setValue(crypto.randomUUID());
  expect(page.get('[type=submit]').attributes('disabled')).toBeDefined();
  await choose(1);
  expect((page.get('#first-key').element as HTMLInputElement).value).toBe('');
  expect(page.get('[aria-label="Codex"]').attributes('aria-pressed')).toBe('true');
});

it('首次 Key 部分成功可继续，也能只重试失败的 Harness', async () => {
  const { page, save, choose } = await firstKey(['opencode', 'dsh']);
  await choose(0);
  save.mockRejectedValueOnce(
    new ApiError(409, { code: 'REVISION_CONFLICT', message: '请核对连接', retryable: true }),
  );
  await page.get('#first-key').setValue(crypto.randomUUID());
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(page.text()).toContain('继续选择模型');
  await page.get('[aria-label="重试 OpenCode"]').trigger('click');
  await flushPromises();
  expect(save.mock.calls.map(([h]) => h)).toEqual(['opencode', 'dsh', 'opencode']);
  expect(page.text()).toContain('开始聊天');
});

it('首次复用本机 Key 仅向新目标传来源，丢失回执后核对同组而不重复写入', async () => {
  const local = {
    id: 'native',
    revision: 4,
    group: 'group',
    alias: '本机',
    origin: 'host',
    enabled: true,
    shareable: true,
    provider: 'deepseek',
    suffix: '1234',
  };
  const { page, save, keys, choose } = await firstKey(['opencode', 'dsh'], (snapshot) => {
    snapshot.harnesses.opencode.entries = [local, { ...local, id: 'other', shareable: false }];
  });
  await choose(0);
  const options = page.findAll('option');
  expect(options).toHaveLength(2);
  await page.get('select').setValue((options[1].element as HTMLOptionElement).value);
  expect(page.find('#first-key').exists()).toBe(false);
  save.mockImplementationOnce(async () => {
    keys.harnesses.dsh.entries = [{ ...local, id: 'stored', origin: null }];
    throw new Error('lost receipt');
  });
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(save).toHaveBeenCalledExactlyOnceWith('dsh', 1, {
    provider: 'deepseek',
    source: { harness: 'opencode', native: true, id: 'native', revision: 4, group: 'group' },
  });
  expect(page.find('[aria-label="重试 DeepSeek Harness"]').exists()).toBe(false);
  expect(page.get('[type=submit]').attributes('disabled')).toBeDefined();
  expect(page.text()).not.toContain('开始聊天');
});

it.each(['title', 'summary', 'configuration'] as const)('%s 用分组区分同名模型，选中后只显示模型名', async (purpose) => {
  const settings = useSettingsStore();
  const harness = mockHarness('opencode');
  harness.models = [first, second].map((item) => ({
    ...item,
    source: 'provider',
    label: '星云（预览）（' + item.connection_label + '）',
    files: null,
    supports_title: true,
    supports_summary: true,
  }));
  settings.accountCapabilities = { harnesses: [harness] };
  settings.accountSettings = mockAccount([harness]).settings;
  const patch = vi.spyOn(settings, 'patchGlobalSettings').mockImplementation(async (change) => {
    Object.assign(settings.accountSettings!, change);
    return settings.globalSettings;
  });
  const panel = mount(BackgroundModelControls, { props: { purpose } });
  const trigger = panel.get('[data-testid="model-picker-trigger"]');
  await trigger.trigger('click');
  const groups = panel.findAll('[role="menu"] [role="group"]');
  expect(groups.map((group) => group.attributes('aria-label'))).toEqual(['主连接', '备用连接']);
  expect(groups.map((group) => group.get('button').text())).toEqual(['星云（预览）', '星云（预览）']);
  await groups[1].get('button').trigger('click');
  await flushPromises();
  expect(Object.values(patch.mock.calls[0][0])[0]).toMatchObject({ model: 'two' });
  expect(trigger.text()).toBe('星云（预览）');
});

it('模型详情仅在悬停、聚焦或点按信息按钮时显示，不改变模型偏好', async ({ onTestFinished }) => {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const { panel, patch } = catalog('codex', [
    {
      ...first,
      supports_effort: true,
      efforts: [{ value: 'high', label: '高' }],
      context_window: 8192,
    },
    { ...second, label: 'Model B', available: false },
  ]);
  const tip = () => document.body.querySelector('[role="tooltip"]');
  const rows = panel
    .findAll('[data-model-group]')
    .map((group) => group.text())
    .join('\n');
  expect(rows).not.toMatch(/思考强度|读附件|联网搜索|同时读附件和联网搜索|执行工具|分派子任务|native-beta/);
  expect(rows).toContain('暂不可用');
  expect(tip()).toBeNull();

  const hover = panel
    .findAllComponents(Tooltip)
    .find((hint) => hint.find('button[aria-label="Model A 详细信息"]').exists())!;
  await hover.trigger('mouseenter');
  await vi.runOnlyPendingTimersAsync();
  const details = tip()?.textContent;
  expect(details).toMatch(/思考强度（1 档）/);
  expect(details).toContain('上下文窗口');
  expect(details).not.toMatch(/读附件|联网搜索|可执行工具|分派子任务/);
  await hover.trigger('mouseleave');
  expect(tip()).toBeNull();

  const info = panel.get('button[aria-label="Model B 详细信息"]');
  await info.trigger('focusin');
  expect(tip()?.textContent).toContain('native-beta');
  expect(info.attributes('aria-description')).toBe(tip()?.textContent);
  const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });
  window.dispatchEvent(escape);
  await flushPromises();
  expect(escape.defaultPrevented).toBe(true);
  expect(tip()).toBeNull();
  await info.trigger('click');
  expect(tip()?.textContent).toContain('固定思考强度');
  document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }));
  await flushPromises();
  expect(tip()).toBeNull();
  expect(patch).not.toHaveBeenCalled();
});

it('按连接折叠、搜索、筛选与重置不会写入偏好，清空后恢复之前的展开状态', async () => {
  const { panel, filter, search, checkboxes, click, patch } = catalog('antigravity', [
    first,
    second,
  ]);
  const heading = panel.get('[data-model-group] h4 button');
  expect(heading.text()).toContain('主连接 · Google');
  expect(panel.text()).toContain('备用连接 · Gemini API Key');
  expect(panel.text()).not.toMatch(/计费|账号额度/);
  expect(panel.text()).toContain('在发送框显示 1 / 2');
  await heading.trigger('click');
  expect(heading.attributes('aria-expanded')).toBe('false');
  expect(checkboxes()).toHaveLength(1);
  await search.setValue('主连接');
  expect(heading.attributes('aria-expanded')).toBe('true');
  expect(checkboxes()[0].element.checked).toBe(true);
  await search.setValue('NATIVE-beta');
  expect(checkboxes()[0].element.checked).toBe(false);
  await filter.setValue('shown');
  expect(checkboxes()).toHaveLength(0);
  await click('清除筛选');
  expect(panel.get('h4 button').attributes('aria-expanded')).toBe('false');
  expect(checkboxes()).toHaveLength(1);
  expect(patch).not.toHaveBeenCalled();
});

it('每个连接独立批量勾选，只操作筛选命中项，保留默认模型和其他连接的勾选', async () => {
  const { panel, checkboxes, click, patch, search } = catalog('antigravity', [
    first,
    { ...first, id: 'other' },
    { ...first, id: 'unmatched', label: 'Model B', native_id: 'B' },
    { ...first, id: 'offline', available: false },
    second,
    { ...second, id: 'another' },
  ]);
  await panel.get('[aria-label="默认模型"]').trigger('click');
  await panel.get('[data-testid="model-option-one"]').trigger('click');
  await flushPromises();
  patch.mockClear();
  const menus = panel.findAll('[data-model-group] [aria-haspopup="menu"]');
  expect(menus).toHaveLength(2);
  await search.setValue('Model A');
  await menus[0].trigger('click');
  await click('一键取消勾选');
  await flushPromises();
  expect(patch).toHaveBeenCalledTimes(1);
  expect(patch).toHaveBeenLastCalledWith({
    harness_preferences: { antigravity: { hidden_models: ['two', 'other'] } },
  });
  expect(panel.find('[role="menu"]').exists()).toBe(false);
  await search.setValue('');
  await menus[1].trigger('click');
  await click('一键全部勾选');
  await flushPromises();
  expect(patch).toHaveBeenCalledTimes(2);
  expect(checkboxes().map((box) => box.element.checked)).toEqual([true, false, true, true, true, true]);
});

it('顶部默认模型区分同名来源，选中隐藏项后恢复显示，改档和清空直接保存', async () => {
  const { panel, filter, checkboxes, click, patch } = catalog('opencode', [
    { ...first, label: 'Model A（预览）（Zen）', source: 'zen', billing: 'unknown' },
    {
      ...first,
      label: 'Model A（预览）（主连接）',
      source: 'go',
      billing: 'unknown',
      id: 'two',
      supports_effort: true,
      efforts: [
        { value: 'default', label: '自动' },
        { value: 'high', label: '高' },
        { value: 'LOW', label: '低' },
      ],
    },
  ]);
  expect(panel.findAll('[data-model-group]')).toHaveLength(2);
  expect(panel.text()).toContain('主连接 · Go');
  expect(panel.text()).toContain('主连接 · Zen');
  expect(panel.findAll('[data-model-group] label[for]').map((row) => row.text())).toEqual([
    'Model A（预览）',
    'Model A（预览）',
  ]);
  await filter.setValue('hidden');
  await click('思考强度');
  const editor = panel.get('[aria-label="配置思考强度"]');
  const custom = editor.get('input');
  await custom.setValue('None');
  await custom.trigger('keydown.enter');
  const choices = editor.findAll('button[aria-pressed]').map((button) => button.text());
  expect(choices.slice(1)).toEqual(['None', 'Low', 'High']);
  await click('保存');
  expect(panel.props('editEfforts')).toHaveBeenCalledWith('two', ['default', 'high', 'LOW', 'None']);
  expect(panel.text()).not.toContain('设为默认');
  const picker = panel.get('[aria-label="默认模型"]');
  await picker.trigger('click');
  const groups = panel.findAll('[role="menu"] [role="group"]');
  expect(groups.map((group) => group.attributes('aria-label'))).toEqual([
    '主连接 · Zen',
    '主连接 · Go',
  ]);
  expect(groups.map((group) => group.get('button').text())).toEqual(['Model A（预览）', 'Model A（预览）']);
  expect(patch).not.toHaveBeenCalled();
  await panel.get('[data-testid="model-option-two"]').trigger('click');
  await flushPromises();
  expect(patch).toHaveBeenCalledWith({
    harness_preferences: { opencode: { default: { model: 'two', effort: 'default' } } },
  });
  expect(picker.text()).toBe('Model A（预览）');
  expect(checkboxes()).toHaveLength(0);
  await click('清除筛选');
  expect(checkboxes().every((c) => c.element.checked)).toBe(true);
  expect(panel.text()).not.toContain('改思考强度');
  const effort = panel.get('[aria-label="默认思考强度"]');
  await effort.trigger('click');
  expect(panel.findAll('[role="menuitem"]').map((o) => o.text())).toEqual(['Default', 'Low', 'High']);
  await click('High');
  await flushPromises();
  expect(patch).toHaveBeenLastCalledWith({
    harness_preferences: { opencode: { default: { model: 'two', effort: 'high' } } },
  });
  expect(effort.text()).toContain('High');
  await picker.trigger('click');
  await panel.get('[data-testid="model-option-one"]').trigger('click');
  await flushPromises();
  expect(patch).toHaveBeenLastCalledWith({
    harness_preferences: { opencode: { default: { model: 'one', effort: null } } },
  });
  expect(panel.find('[aria-label="默认思考强度"]').exists()).toBe(false);
  await click('清空默认');
  await flushPromises();
  expect(patch).toHaveBeenLastCalledWith({ harness_preferences: { opencode: { default: null } } });
  expect(picker.text()).toContain('未设置');
  expect(checkboxes().every((c) => c.element.checked)).toBe(true);
});

it('单连接目录只在组标题显示连接，可在已隐藏筛选中恢复展示', async () => {
  const { panel, filter, checkboxes, patch } = catalog('codex', [
    { ...first, id: 'two', label: 'Model A（主连接）' },
  ]);
  expect(panel.get('[data-model-group] h4').text()).toContain('主连接');
  expect(panel.get('[data-model-group] label').text()).not.toContain('主连接');
  expect(
    panel
      .get('[data-model-group]')
      .text()
      .match(/Model A/g),
  ).toHaveLength(1);
  await filter.setValue('hidden');
  await checkboxes()[0].setValue(true);
  await flushPromises();
  expect(patch).toHaveBeenCalledWith({ harness_preferences: { codex: { hidden_models: [] } } });
  expect(checkboxes()).toHaveLength(0);
  await filter.setValue('shown');
  expect(checkboxes()[0].element.checked).toBe(true);
});

it('显示勾选即时更新，保存期间可继续勾选并撤回', async () => {
  const { checkboxes, panel, patch } = catalog('codex', [first, second]);
  const firstWrite = deferred<void>();
  const save = patch.getMockImplementation()!;
  patch.mockImplementationOnce(async (change) => {
    await firstWrite.promise;
    await save(change);
  });
  const [one, two] = checkboxes();
  await one.setValue(false);
  expect(one.element.checked).toBe(false);
  expect(checkboxes().every((box) => !box.element.disabled)).toBe(true);
  await two.setValue(true);
  await one.setValue(true);
  expect(panel.text()).toContain('在发送框显示 2 / 2');
  expect(patch).toHaveBeenCalledTimes(1);

  firstWrite.resolve();
  await flushPromises();
  expect(patch).toHaveBeenCalledTimes(2);
  expect(patch).toHaveBeenLastCalledWith({ harness_preferences: { codex: { hidden_models: [] } } });
  expect(checkboxes().every((box) => box.element.checked)).toBe(true);
});

it('显示勾选保存失败时恢复已确认的选择，不写入剩余勾选', async () => {
  const { checkboxes, patch } = catalog('codex', [first, second]);
  const firstWrite = deferred<void>();
  patch.mockReturnValueOnce(firstWrite.promise);
  const [one, two] = checkboxes();
  await one.setValue(false);
  await two.setValue(true);

  firstWrite.reject(new Error('保存失败'));
  await flushPromises();
  expect(patch).toHaveBeenCalledTimes(1);
  expect(checkboxes().map((box) => box.element.checked)).toEqual([true, false]);
});

async function firstUseImports(onlyMissing = false) {
  const mock = new MockCurioServer({ persist: false });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  afterTest(() => {
    mock.clearAllTimers();
    setTransportForTest(null);
  });
  const projects = useProjectStore();
  await projects.refresh();
  const settings = useSettingsStore();
  const harnesses = ['codex', 'opencode', 'antigravity', 'dsh'].map((id) => ({
    ...mockHarness(id),
    program_detected: id !== 'dsh',
    available: id === 'codex',
    models:
      id === 'codex'
        ? [{ ...first, files: null, supports_title: true, supports_summary: true }]
        : [],
  }));
  settings.accountCapabilities = { harnesses };
  settings.accountSettings = mockAccount(harnesses).settings;
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue({ harnesses });
  const confirm = vi.spyOn(settings, 'confirmChoice').mockResolvedValue();
  const catalog = vi.spyOn(mock.api, 'catalog');
  const candidates = [
    {
      import_id: '1'.repeat(64),
      path: '/a/site',
      names: { codex: 'Website', opencode: '官网' },
      named_by: ['codex', 'opencode'],
    },
    {
      import_id: '2'.repeat(64),
      path: '/b/site',
      names: { codex: 'site', opencode: '官网' },
      named_by: ['opencode'],
    },
    { import_id: '3'.repeat(64), path: '/old', names: { dsh: '已卸载' }, named_by: [] },
  ];
  vi.spyOn(mock.api, 'development').mockResolvedValue(
    onlyMissing ? candidates.slice(-1) : candidates,
  );
  const page = mount(FirstUsePage, { global: { plugins: [getActivePinia()!] } });
  const button = (label: string) => page.findAll('button').find((b) => b.text() === label)!;
  await flushPromises();
  return { page, button, confirm, catalog, mock };
}

it('首次安装语音时可直接导入项目，离开欢迎页后模型就绪即启用', async () => {
  const auth = useAuthStore();
  const request = deferred<SpeechModel>();
  const speech = vi
    .spyOn(auth.client, 'speechModel')
    .mockReturnValueOnce(request.promise)
    .mockResolvedValue({ state: 'ready', received: 4, total: 4 });
  const { page, button, confirm } = await firstUseImports();
  const settings = useSettingsStore();
  expect(speech).not.toHaveBeenCalled();
  vi.useFakeTimers();
  afterTest(() => { vi.useRealTimers(); });
  await button('安装语音输入模块').trigger('click');
  expect(speech).toHaveBeenCalledWith('download');
  expect(page.text()).toContain('正在后台安装中');
  expect(page.find('[aria-label="语音模型下载进度"]').exists()).toBe(true);
  request.resolve({ state: 'downloading', received: 1, total: 4 });
  await flushPromises();
  expect(page.get<HTMLProgressElement>('[aria-label="语音模型下载进度"]').element.value).toBe(25);
  expect(settings.voiceEnabled).toBe(false);
  await button('导入项目').trigger('click');
  await button('不导入').trigger('click');
  expect(confirm).toHaveBeenCalledOnce();
  page.unmount();
  await vi.advanceTimersByTimeAsync(1000);
  expect(speech).toHaveBeenLastCalledWith();
  expect(settings.voiceEnabled).toBe(true);
});

it('首次安装语音失败可重试，已安装时不重复下载，开始聊天保持可用', async () => {
  const speech = vi
    .spyOn(useAuthStore().client, 'speechModel')
    .mockResolvedValueOnce({ state: 'failed', received: 0, total: 4 })
    .mockResolvedValueOnce({ state: 'ready', received: 4, total: 4 });
  const { page, button, confirm } = await firstUseImports(true);
  await button('安装语音输入模块').trigger('click');
  await flushPromises();
  expect(page.get('[role=alert]').text()).toContain('重试');
  await button('安装语音输入模块').trigger('click');
  await flushPromises();
  expect(page.text()).toContain('语音输入已启用');
  expect(button('安装语音输入模块')).toBeUndefined();
  expect(speech).toHaveBeenCalledTimes(2);
  await button('开始聊天').trigger('click');
  expect(confirm).toHaveBeenCalledOnce();
});

it('首次导入只处理勾选目录，等待会话批次完成，项目菜单可核对失败项', async () => {
  const { page, button, confirm, mock } = await firstUseImports();
  afterTest(clearToasts);
  await button('导入项目').trigger('click');
  const rows = page.findAll('article');
  const sessions = Array.from({ length: 13 }, (_, i) => ({
    session_id: String(i).padStart(64, '0'),
    title: '记录' + i,
    harness_id: 'codex',
    updated_at: '2026-12-31T09:00:00Z',
    model: null,
    count: 1,
  }));
  const last = deferred<void>();
  const batches: string[][] = [];
  vi.mocked(mock.api.development).mockImplementation(async <T,>(path: string, data: object) => {
    if (path.endsWith('/list')) return { sessions, unavailable: [] } as T;
    const ids = (data as { session_ids: string[] }).session_ids;
    batches.push(ids);
    if (batches.length === 1) return { imported: ids, skipped: [], failed: [] } as T;
    await last.promise;
    return { imported: [], skipped: [], failed: ids } as T;
  });
  const dialog = () => new DOMWrapper(document.body).get('[role="dialog"][aria-label="导入会话"]');
  for (const row of rows) {
    await row
      .findAll('button')
      .find((el) => el.text() === '导入会话')!
      .trigger('click');
    await vi.waitFor(() => expect(dialog().findAll('article')).toHaveLength(13));
    for (const name of ['全选', '确定'])
      await dialog()
        .findAll('button')
        .find((el) => el.text() === name)!
        .trigger('click');
  }
  await rows[0].get('input').setValue(false);
  await button('导入（1）').trigger('click');
  await flushPromises();
  expect(batches.map((batch) => batch.length)).toEqual([12, 1]);
  expect(confirm).not.toHaveBeenCalled();
  last.resolve();
  await flushPromises();
  expect(confirm).toHaveBeenCalledOnce();
  expect(useToasts().items.at(-1)?.variant).toBe('warning');
  const projects = useProjectStore();
  await projects.refresh();
  const project = projects.projects.find((p) => p.development?.path === '/b/site')!;
  mount(SessionImportDialog, {
    props: { project, open: true },
    global: { plugins: [getActivePinia()!] },
  });
  await flushPromises();
  expect(
    dialog()
      .findAll('input:checked')
      .map((el) => el.attributes('aria-label')),
  ).toEqual(['导入 记录12']);
});

it('首次导入按真实目录默认全选，拖动改变命名优先级，手选和勾选跨筛选保留', async () => {
  const { page, button, confirm, catalog } = await firstUseImports();
  await button('导入项目').trigger('click');
  expect(confirm).not.toHaveBeenCalled();
  expect(page.find('[aria-label="首次选择"]').exists()).toBe(false);
  expect(page.findAll('article')).toHaveLength(2);
  expect(page.text()).not.toContain('已卸载');
  expect(button('导入（2）').element.disabled).toBe(false);
  await button('取消全选').trigger('click');
  expect(button('导入（0）').element.disabled).toBe(true);
  expect(button('不导入').element.disabled).toBe(false);
  await button('全选').trigger('click');

  const source = button('OpenCode');
  const strip = source.element.parentElement!;
  strip.setPointerCapture = vi.fn();
  vi.spyOn(button('Codex').element, 'getBoundingClientRect').mockReturnValue(
    new DOMRect(0, 0, 80, 40),
  );
  await source.trigger('pointerdown', { button: 0, pointerId: 1, clientX: 120, clientY: 10 });
  await source.trigger('pointermove', { pointerId: 1, clientX: 20, clientY: 10 });
  await source.trigger('pointerup', { pointerId: 1, clientX: 20, clientY: 10 });
  expect(page.findAll('article').map((row) => row.get('[aria-expanded]').text())).toEqual([
    '官网',
    '官网',
  ]);
  expect(page.find('[role=alert]').exists()).toBe(false);
  expect(button('导入（2）').element.disabled).toBe(false);
  const current = () => page.get('article button[aria-expanded]');
  expect(current().text()).toBe('官网');
  await current().trigger('click');
  const options = new DOMWrapper(document.body);
  await vi.waitFor(() => expect(options.find('[aria-label$="的项目名"]').exists()).toBe(true));
  await options.get('[aria-label$="的项目名"] button:nth-child(2)').trigger('click');
  expect(current().text()).toBe('Website');
  expect(button('导入（2）').element.disabled).toBe(false);
  await button('OpenCode').trigger('keydown', { altKey: true, key: 'ArrowRight' });
  await page.findAll('input[type=checkbox]')[1].setValue(false);
  await button('Codex').trigger('click');
  await button('导入（1）').trigger('click');
  await flushPromises();
  expect(catalog).toHaveBeenCalledWith(
    {
      kind: 'import_projects',
      imports: [{ import_id: '1'.repeat(64), title: 'Website', working_directory: '/a/site' }],
    },
    expect.anything(),
  );
  expect(confirm).toHaveBeenCalledWith('codex', 'one', null);
});

it.each([true, false])('首次导入可跳过，未安装来源不触发导入页（仅未安装 %s）', async (missing) => {
  const { button, catalog, confirm } = await firstUseImports(missing);
  if (missing) await button('开始聊天').trigger('click');
  else {
    await button('导入项目').trigger('click');
    await button('不导入').trigger('click');
  }
  expect(catalog).not.toHaveBeenCalled();
  expect(confirm).toHaveBeenCalledOnce();
});
