import { webcrypto } from 'node:crypto';
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { IdentityClient } from '@/api/auth';
import { MockIdentityServer } from '@/api/mock/identity';
import { browserLogin, matchesCallback, type Adapter } from '@/lib/personal';
import { clearToasts, useToasts } from '@/lib/toast';
import type { ModelCapability } from '@/types/api';
import { mockHarness, mockAccount } from '@/api/mock/accountHarness';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { useUsageStore } from '@/stores/usage';
import type { NativeListing } from '@/types/auth';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import AccountHarnessPanel from '@/components/settings/AccountHarnessPanel.vue';
import { deferred } from '../workspaceFixture';

const programStub = {
  name: 'ProgramPanel',
  methods: { reload: vi.fn(), sync: vi.fn() },
  template: '<section>安装与版本</section>',
};
const body = () => new DOMWrapper(document.body);
const panel = () => body().get('.account-panel');
const dialog = () => body().get('[role="dialog"]');
const click = async (label: string, root = panel()) => {
  const el = root.findAll('button').find((b) => b.text() === label);
  expect(el, label).toBeDefined();
  await vi.waitFor(() => expect(el!.element.disabled).toBe(false));
  el!.element.click();
  await flushPromises();
};
const submit = async () => {
  await panel().get('form').trigger('submit');
  await flushPromises();
};
const confirm = async (label: string) => {
  expect(dialog().attributes('aria-label')).toBe(label);
  await click(label, dialog());
  await flushPromises();
};
const secret = () => panel().get<HTMLInputElement>('input[type=password]');
const select = () => panel().get<HTMLSelectElement>('select');
const capture = () => JSON.stringify([localStorage, sessionStorage, getActivePinia()!.state.value]);
const sample = (id: string): ModelCapability => ({
  id: 'sample',
  label: '新模型',
  native_id: 'native',
  connection_id: id,
  connection_label: '我的连接',
  available: true,
  supports_effort: false,
  efforts: [],
  files: { vision: false, readable_extensions: [], native_image_extensions: [] },
});

enableAutoUnmount(afterEach);
beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.stubGlobal('crypto', webcrypto);
  vi.stubGlobal('innerWidth', 1280);
  vi.spyOn(window, 'open').mockReturnValue(null);
  setActivePinia(createPinia());
});
afterEach(() => {
  delete document.documentElement.dataset.curioDesktop;
  clearToasts();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function setup(harnessId: Adapter, entry: 'local' | 'public' = 'local') {
  const server = new MockIdentityServer();
  const owner = new IdentityClient(server.browser());
  const password = crypto.randomUUID();
  const pair = { password, password_confirm: password };
  await owner.check();
  await owner.setup(pair);
  await owner.check();
  await owner.login({ password, remember: true });
  const policy = await owner.admin.policy();
  if (entry === 'public') {
    await owner.admin.domains({ previous: [], domains: ['chat.example.org'] });
    await owner.admin.setNetwork(policy.revision, true);
  }
  const send = vi.fn(server.browser(entry));
  vi.stubGlobal('fetch', send);
  const auth = useAuthStore();
  await auth.check();
  await auth.client.login({ password, remember: true });
  const page = await auth.client.personalPage(harnessId);
  expect(page.enabled).toBe(true);
  const settings = useSettingsStore();
  const fixture = mockHarness(harnessId);
  const info = {
    ...fixture,
    harness_id: harnessId,
    global_enabled: true,
    personal_enabled: true,
    available: false,
    reason: 'LOGIN_REQUIRED',
    files: null,
    models: [],
    connection_status: 'disconnected' as const,
    connection_message: null,
    auth_status: 'unauthenticated' as const,
    auth_account: null,
    default_model: null,
    default_effort: null,
    supported_usage_fields: { context: false, five_hour: false, week: false },
    checked_at: new Date().toISOString(),
  };
  function setCaps(models: ModelCapability[] = [], global = true) {
    const caps = {
      ...info,
      models: models.map((m) => ({
        ...m,
        supports_title: true,
        supports_summary: true,
        files: m.files ?? null,
      })),
      global_enabled: global,
      available: global && models.length > 0,
    };
    settings.accountCapabilities = { harnesses: [caps] };
    settings.accountSettings ??= { ...mockAccount([caps]).settings, first_use_confirmed: true };
  }
  setCaps();
  vi.spyOn(settings, 'refreshCapabilities').mockImplementation(
    async () => settings.accountCapabilities!,
  );
  const initialRevision = (await auth.client.personalPage(harnessId)).revision;
  send.mockClear();
  async function openPanel() {
    const wrapper = mount(AccountHarnessPanel, {
      attachTo: document.body,
      global: { plugins: [getActivePinia()!], stubs: { ProgramPanel: programStub } },
      props: { harnessId },
    });
    await flushPromises();
    expect(panel().get('#harness-connection').text()).toBe('连接');
    return wrapper;
  }
  return {
    owner,
    policy,
    auth,
    settings,
    send,
    setCaps,
    openPanel,
    api: auth.client.connections(harnessId),
    initialRevision,
  };
}

it('管理员跨设备管理同一连接，自动加载设置不触发检查', async () => {
  const { owner, auth, openPanel, send } = await setup('opencode');
  await openPanel();
  expect(panel().text()).toContain('添加连接');
  expect(panel().text()).not.toContain('检查连接');
  expect(panel().text()).not.toMatch(/全局启用|为我启用/);
  expect(send.mock.calls.map(([path]) => path)).toEqual([
    '/api/v1/connection/opencode',
    '/api/v1/connection/opencode/native',
  ]);
  await click('添加连接');
  await select().setValue('free');
  await submit();
  expect(dialog().text()).toContain('OpenCode Free');
  await confirm('添加连接');
  expect((await auth.client.personalPage('opencode')).connections).toHaveLength(1);
  expect((await owner.personalPage('opencode')).connections).toHaveLength(1);
  await click('停用连接');
  await confirm('停用连接');
  expect(panel().text()).toContain('已停用');
  expect(panel().text()).not.toContain('断开连接');
  await click('管理连接');
  await click('断开连接');
  await confirm('断开连接');
  expect(panel().find('article').exists()).toBe(false);
});

it('真实适配器页按权限挂载安装与版本，初次读取不触发授权和验证', async () => {
  const { openPanel, send } = await setup('antigravity');
  await openPanel();
  expect(panel().text()).toContain('安装与版本');
  expect(panel().get<HTMLButtonElement>('[aria-label^="启用 "]').element.disabled).toBe(false);
  expect(send.mock.calls.map(([path]) => path)).toEqual([
    '/api/v1/connection/antigravity',
    '/api/v1/connection/antigravity/native',
  ]);
  expect(panel().text()).not.toContain('主机登录');
});

it.each([
  ['codex', 'Codex', false, 'connection'],
  ['antigravity', 'Antigravity', true, 'models'],
  ['dsh', 'DeepSeek Harness', false, 'connection'],
] as const)('管理员进入 %s 时按快捷入口定位个人设置', async (harness, name, models, target) => {
  const { setCaps, send, auth, api } = await setup(harness);
  if (harness === 'codex') {
    const { revision } = await auth.client.personalPage(harness);
    await api.create(revision, '已有连接', { kind: 'api_key', key: crypto.randomUUID() });
    send.mockClear();
  }
  if (models) setCaps([sample('own')]);
  const connectionTarget = { harness };
  mount(SettingsModal, {
    attachTo: document.body,
    global: { plugins: [getActivePinia()!], stubs: { ProgramPanel: programStub } },
    props: { open: true, connectionTarget },
  });
  await flushPromises();
  expect(panel().text()).toContain('安装与版本');
  expect(document.activeElement).toBe(panel().get('#harness-connection').element);
  await click('Harness 设置', body());
  await click('模型与搜索', body());
  await click('前往 ' + name + ' 设置', body());
  const group = body().get('[aria-controls="harness-settings-tabs"]');
  expect(group.attributes('aria-expanded')).toBe('true');
  expect(document.activeElement).toBe(panel().get('#harness-' + target).element);
  if (harness === 'codex') {
    expect(panel().text()).toContain('请点一下「检查连接」');
  }
  const writes = send.mock.calls.filter(([, init]) => (init.method ?? 'GET') !== 'GET');
  expect(writes).toEqual([]);
});

it('只用连接区的启用开关即可停用并重新启用，不需要全局管理请求', async () => {
  const { send, openPanel } = await setup('opencode');
  await openPanel();
  const toggle = panel().get('[aria-label="启用 OpenCode"]');
  expect(toggle.attributes('aria-checked')).toBe('true');
  await toggle.trigger('click');
  await flushPromises();
  await confirm('停用 Harness');
  expect(toggle.attributes('aria-checked')).toBe('false');
  await toggle.trigger('click');
  await flushPromises();
  expect(toggle.attributes('aria-checked')).toBe('true');
  expect(send.mock.calls.filter(([, init]) => init.method === 'PATCH').map(([url]) => url))
    .toEqual(Array(2).fill('/api/v1/connection/opencode/activation'));
});

it('自定义服务直接保存地址，换地址清空密钥，替换时回填地址', async () => {
  const { send, openPanel } = await setup('dsh');
  await openPanel();
  await click('添加连接');
  await select().setValue('custom');
  const address = panel().get('input[type=url]');
  await address.setValue('https://one.example.org');
  await panel().findAll('input[type=text]')[0].setValue('研究');
  await panel().findAll('input[type=text]')[1].setValue('native');
  const key = crypto.randomUUID();
  await secret().setValue(key);
  expect(capture()).not.toContain(key);
  const url = 'https://two.example.org/v1';
  await address.setValue(url);
  expect(secret().element.value).toBe('');
  await secret().setValue(key);
  expect(panel().text()).toContain(url + '/chat/completions');
  await submit();
  expect(body().find('[role="dialog"]').exists()).toBe(false);
  expect(send.mock.calls.some(([path]) => path.endsWith('/endpoints'))).toBe(false);
  const writes = send.mock.calls.filter(([, init]) => String(init.body).includes(key));
  expect(writes).toHaveLength(1);
  expect(JSON.parse(String(writes[0][1].body))).toMatchObject({
    base_url: url,
    key,
    models: [{ id: 'native' }],
  });
  expect(capture() + body().html()).not.toContain(key);
  await click('管理连接');
  await click('替换连接');
  expect(panel().get<HTMLInputElement>('input[type=url]').element.value).toBe(url);
  expect(secret().element.value).toBe('');
  await secret().setValue(crypto.randomUUID());
  await submit();
  await click('取消', dialog());
  expect(secret().element.value).toBe('');
});

it('迁移的 OpenCode 自定义连接逐项展示旧模型，替换只提交填写的地址和首个模型', async () => {
  const { initialRevision, api, auth, owner, openPanel, policy, send } = await setup('opencode');
  const endpoints = await owner.admin.approveEndpoint(policy.revision, {
    harness_id: 'opencode',
    base_url: 'https://approved.example.org/v1',
  });
  const endpoint_id = endpoints.items[0].id;
  const page = await api.create(initialRevision, '个人服务', {
    kind: 'custom',
    endpoint_id,
    protocol: 'openai_chat',
    models: [{ id: 'first' }],
  });
  const item = page.connections[0];
  item.models.push({ id: 'second' });
  item.pending_approval = true;
  item.endpoint_id = null;
  vi.spyOn(auth.client, 'personalPage').mockResolvedValueOnce(page);
  await openPanel();
  expect(panel().text()).not.toContain('检查连接');
  await click('替换连接');
  expect(select().element.value).toBe('custom');
  expect(panel().get('details').text()).toContain('2 个模型');
  expect(panel().get('details').text()).toContain('second');
  const id = panel().findAll<HTMLInputElement>('input[type=text]')[1];
  expect(id.element.value).toBe('first');
  await id.setValue('third');
  expect(panel().text()).toContain('原来的思考强度设置会重置');
  await id.setValue('first');
  await panel().get('input[type=url]').setValue(endpoints.items[0].base_url);
  expect(panel().text()).toContain('不会沿用之前的 Key');
  expect(secret().element.value).toBe('');
  send.mockClear();
  await submit();
  expect(dialog().text()).toContain('保留你之前的模型列表和思考强度设置');
  await confirm('替换连接');
  const posts = send.mock.calls.filter(([, init]) => init.method === 'POST');
  expect(posts).toHaveLength(1);
  expect(JSON.parse(String(posts[0][1].body))).toEqual({
    alias: '个人服务',
    kind: 'custom',
    model_id: 'first',
    base_url: endpoints.items[0].base_url,
    replace_id: item.id,
  });
});

it('登录 Codex 在授权前提示本人开启设备代码登录并防范钓鱼，切换方式不发起登录', async () => {
  const { openPanel, send } = await setup('codex', 'public');
  await openPanel();
  await click('添加连接');
  const notice = panel().get('[role="note"]');
  expect(notice.attributes('id')).toBe(select().attributes('aria-describedby'));
  expect(notice.text()).toContain('自己的 ChatGPT 账号');
  expect(notice.text()).toContain('设置 → 安全');
  expect(notice.text()).toContain('为 Codex、Excel、PowerPoint 和 Word 启用设备代码登录');
  expect(notice.text()).toContain('在手机或远程浏览器中');
  expect(notice.text()).toContain('防钓鱼');
  expect(notice.text()).toContain('切勿把设备码发给任何人');
  expect(panel().text()).not.toContain('计费');
  await select().setValue('api_key');
  expect(panel().find('[role="note"]').exists()).toBe(false);
  expect(select().attributes('aria-describedby')).toBeUndefined();
  await select().setValue('login');
  expect(panel().get('[role="note"]').text()).toContain('设备代码登录');
  expect(send.mock.calls.some(([path]) => path.endsWith('/login/start'))).toBe(false);
  await submit();
  await confirm('开始授权');
  expect(window.open).not.toHaveBeenCalled();
  expect(panel().get('code').text()).toBe('DEMO');
  const request = send.mock.calls.find(([path]) => path.endsWith('/login/start'))!;
  expect(JSON.parse(String(request[1].body))).not.toHaveProperty('prefer_browser');
});

it.each([false, true])('保留网页登录链接，桌面端跳过空白弹窗（桌面 %s）', async (desktop) => {
  const clicks = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  if (desktop) document.documentElement.dataset.curioDesktop = '';
  const { openPanel, send, auth } = await setup('codex');
  await openPanel();
  const page = await auth.client.personalPage('codex');
  const web = browserLogin('codex')!;
  const url =
    web.login +
    '?' +
    new URLSearchParams({
      ...web.parameters,
      state: 's'.repeat(43),
      code_challenge: 'a'.repeat(43),
    });
  const login = {
    login_id: crypto.randomUUID(),
    state: 'pending',
    device_code: null,
    url,
    expires_at: new Date(Date.now() + 300000).toISOString(),
  };
  await click('添加连接');
  expect(panel().text()).toContain('无需打开设备码登录');
  await submit();
  expect(window.open).not.toHaveBeenCalled();
  send.mockResolvedValueOnce(Response.json({ ...page, login }));
  await confirm('开始授权');
  expect(window.open).toHaveBeenCalledTimes(desktop ? 0 : 1);
  expect(panel().get('a').attributes('href')).toBe(url);
  expect(panel().text()).toContain('手动打开登录页');
  expect(panel().find('code').exists()).toBe(false);
  expect(capture()).not.toContain(url);
  send.mockResolvedValueOnce(Response.json({ ...page, login }));
  await click('刷新授权状态');
  expect(window.open).toHaveBeenCalledTimes(desktop ? 0 : 1);
  expect(clicks).toHaveBeenCalledTimes(desktop ? 1 : 0);
  if (desktop) expect(clicks.mock.instances[0]).toMatchObject({ href: url, target: '_blank' });
  const starts = send.mock.calls.filter(([path]) => path.endsWith('/login/start'));
  expect(starts).toHaveLength(1);
  expect(JSON.parse(String(starts[0][1].body))).toEqual({ alias: 'Codex', prefer_browser: true });
});

it('本机明确选择设备代码时不打开网页登录窗口', async () => {
  const { openPanel } = await setup('codex');
  await openPanel();
  await click('添加连接');
  await click('改用设备码登录');
  expect(panel().text()).toContain('切勿把设备码发给任何人');
  await submit();
  await confirm('开始授权');
  expect(window.open).not.toHaveBeenCalled();
  expect(panel().get('code').text()).toBe('DEMO');
});

it('本机弹窗使原标签页进入后台后仍保留原授权，保留已显示的设备码', async () => {
  const { openPanel, auth, send } = await setup('codex');
  await openPanel();
  await click('添加连接');
  await submit();
  const close = vi.fn();
  vi.mocked(window.open).mockImplementationOnce(() => {
    auth.masked = true;
    return {
      document: document.implementation.createHTMLDocument(),
      location: { href: 'about:blank' },
      close,
    } as unknown as Window;
  });
  await confirm('开始授权');
  expect(close).toHaveBeenCalledTimes(1);
  expect(panel().get('code').text()).toBe('DEMO');
  auth.masked = false;
  await flushPromises();
  expect(panel().get('code').text()).toBe('DEMO');
  expect(send.mock.calls.filter(([path]) => path.endsWith('/login/start'))).toHaveLength(1);
});

it('Codex 追加订阅并按连接改名和断开，保留原账号', async () => {
  const { api, auth, openPanel } = await setup('codex');
  let page = await auth.client.personalPage('codex');
  for (const name of ['Codex', 'Codex 2']) {
    const pending = await api.create(page.revision, name, { kind: 'login' });
    page = await api.poll(pending.login!.login_id);
  }
  const [first, second] = page.connections;
  expect(page.connections.map((c) => c.alias)).toEqual(['Codex', 'Codex 2']);
  await openPanel();
  await click('添加连接');
  expect(panel().get<HTMLInputElement>('input[type=text]').element.placeholder).toBe('Codex 3');
  const renamed = await api.update(second, { alias: '工作账号' });
  expect(renamed.connections[1].alias).toBe('工作账号');
  expect((await api.disconnect(renamed.connections[1])).connections).toEqual([first]);
});

it('Codex 个人 Key 仅在确认后提交一次，替换和切换授权方式清空密钥', async () => {
  const { auth, openPanel, send, owner } = await setup('codex');
  await openPanel();
  const page = await auth.client.personalPage('codex');
  await click('添加连接');
  await select().setValue('api_key');
  const key = crypto.randomUUID();
  await secret().setValue(key);
  await submit();
  expect(dialog().text()).toContain('OpenAI API Key');
  expect(dialog().text()).toContain('OpenAI 官方 API');
  expect(capture() + body().html()).not.toContain(key);
  expect(send.mock.calls.some(([, init]) => String(init.body).includes(key))).toBe(false);
  await confirm('添加连接');
  const writes = send.mock.calls.filter(([, init]) => String(init.body).includes(key));
  expect(writes).toHaveLength(1);
  const [path, init] = writes[0];
  expect([path, init.method]).toEqual(['/api/v1/connection/codex/connections', 'POST']);
  expect(new Headers(init.headers).get('If-Match')).toBe(JSON.stringify(String(page.revision)));
  expect(JSON.parse(String(init.body))).toEqual({ alias: 'OpenAI API Key', key });
  const saved = await auth.client.personalPage('codex');
  expect(saved.connections).toEqual([
    expect.objectContaining({ method: 'api_key', provider: 'openai', kind: 'codex' }),
  ]);
  expect((await owner.personalPage('codex')).connections).toEqual(saved.connections);
  expect(capture() + body().html() + JSON.stringify(saved)).not.toContain(key);
  await click('添加连接');
  expect(panel().text()).toContain('复制本机已有账号');
  expect(send.mock.calls.some(([path]) => path.includes('/local/'))).toBe(false);
  await click('取消');
  await click('管理连接');
  await click('替换连接');
  expect(select().element.value).toBe('api_key');
  expect(secret().element.value).toBe('');
  await secret().setValue(key);
  await select().setValue('login');
  expect(panel().text()).toContain('改用设备码登录');
  await select().setValue('api_key');
  expect(panel().text()).not.toContain('设备码登录');
  expect(secret().element.value).toBe('');
});

it.each(['codex', 'opencode', 'dsh', 'antigravity'] as const)(
  '%s 在当前面板内完成授权，无持久凭据',
  async (harness) => {
    const { auth, openPanel, send } = await setup(harness);
    await openPanel();
    await click('添加连接');
    expect(panel().text().includes('设备码登录')).toBe(harness === 'codex');
    if (harness === 'codex') expect(select().element.selectedOptions[0]?.text).toBe('登录 Codex');
    if (harness !== 'codex') await panel().get('input[type=text]').setValue('我的授权');
    await submit();
    await confirm('开始授权');
    const link = panel().get('a');
    expect(link.attributes('referrerpolicy')).toBe('no-referrer');
    expect(link.attributes('rel')).toContain('noopener');
    expect(capture()).not.toContain(link.attributes('href'));
    if (harness === 'antigravity') {
      const code = `4/${crypto.randomUUID()}`;
      await secret().setValue('https://antigravity.google/oauth-callback?state=old&code=' + code);
      await submit();
      expect(secret().element.value).toBe('');
      expect(panel().text()).toContain('请粘贴本次授权码');
      expect(
        matchesCallback(
          harness,
          link.attributes('href')!,
          'https://antigravity.google/oauth-callback?state=synthetic&code=' + code,
        ),
      ).toBe(true);
      expect(send.mock.calls.some(([path]) => path.endsWith('/login/complete'))).toBe(false);
      await secret().setValue(code);
      await submit();
      expect(capture() + body().html()).not.toContain(code);
      expect(send.mock.calls.filter(([, init]) => String(init.body).includes(code))).toHaveLength(
        1,
      );
    } else {
      await click('刷新授权状态');
      if (harness === 'dsh') {
        expect(panel().text()).toContain('m***');
        expect((await auth.client.personalPage(harness)).connections.length).toBe(0);
        await click('确认使用此账号');
      }
    }
    expect(panel().find('a').exists()).toBe(false);
    expect(panel().text()).toContain('登录成功');
    expect((await auth.client.personalPage(harness)).connections).toHaveLength(1);
  },
);

it.each(['local', 'public'] as const)(
  '迁入 Codex 连接无有效模型目录，%s 入口均可直接检查',
  async (entry) => {
    const { api, auth, openPanel, send } = await setup('codex', entry);
    const { revision } = await auth.client.personalPage('codex');
    const page = await api.create(revision, '旧连接', {
      kind: 'api_key',
      key: crypto.randomUUID(),
    });
    vi.spyOn(auth.client, 'personalPage').mockResolvedValueOnce(page);
    send.mockClear();
    await openPanel();
    const writes = () => send.mock.calls.filter(([, init]) => init.method === 'POST');
    expect(writes()).toHaveLength(0);
    expect(panel().text()).not.toMatch(/请添加|重新授权/);
    expect(panel().text()).not.toMatch(/仅限本机使用|允许跨设备使用/);
    expect(panel().text()).toContain('请点一下「检查连接」');
    await click('检查连接');
    expect(writes()).toHaveLength(0);
    await confirm('检查连接');
    expect(writes().map(([path]) => path)).toEqual(['/api/v1/connection/codex/check']);
  },
);

it.each([
  ['LOGIN_REQUIRED', '重新授权或检查 Key'],
  ['PROXY_UNAVAILABLE', '代理设置'],
  ['CONNECTION_CHECK_TIMEOUT', '检查连接超时'],
  ['CONNECTION_CATALOG_TIMEOUT', '拉取模型列表或检查账号超时'],
  ['CONNECTION_REFRESH_TIMEOUT', '刷新账号授权超时'],
  ['CONNECTION_PROGRAM_TIMEOUT', '检查程序超时'],
  ['CODEX_DNS_FAILED', '无法连接到 Codex 服务地址'],
  ['HARNESS_UNAVAILABLE', 'Harness 可以正常运行'],
  ['MODEL_UNAVAILABLE', '检查账号权限'],
  ['CODEX_UNREACHABLE', '连不上 Codex'],
  ['UNRECOGNIZED', '暂不确定检查结果'],
  ['offline', '暂不确定检查结果'],
])('个人连接复检 %s 只显示安全提示，重读时不重交', async (code, expected) => {
  const { api, auth, openPanel, send } = await setup('codex');
  const { revision } = await auth.client.personalPage('codex');
  await api.create(revision, '我的连接', { kind: 'api_key', key: crypto.randomUUID() });
  await openPanel();
  await click('检查连接');
  send.mockClear();
  const privateText = crypto.randomUUID();
  if (code === 'offline') send.mockRejectedValueOnce(new Error(privateText));
  else send.mockResolvedValueOnce(Response.json({ code, message: privateText }, { status: 503 }));
  await confirm('检查连接');
  expect(panel().text()).toContain(expected);
  expect(panel().text()).not.toContain('暂不确定操作是否成功');
  expect(body().html() + capture()).not.toContain(privateText);
  if (code === 'offline') {
    expect(auth.masked).toBe(true);
    expect(send).toHaveBeenCalledTimes(1);
    await auth.check();
    await flushPromises();
  }
  expect(
    send.mock.calls.filter(([, init]) => init.method === 'POST').map(([path]) => path),
  ).toEqual(['/api/v1/connection/codex/check']);
  expect(send.mock.calls.some(([path]) => path === '/api/v1/connection/codex')).toBe(true);
  expect(useToasts().items).toHaveLength(0);
  await click('检查连接');
  await confirm('检查连接');
  expect(panel().text()).not.toContain(expected);
  expect(useToasts().items.at(-1)?.title).toBe('连接检查完成。');
});

it('检查请求完成但能力重读失败时不报告成功，刷新只读页面', async () => {
  const { api, auth, openPanel, send } = await setup('codex');
  const { revision } = await auth.client.personalPage('codex');
  await api.create(revision, '我的连接', { kind: 'api_key', key: crypto.randomUUID() });
  await openPanel();
  const refresh = vi.mocked(useSettingsStore().refreshCapabilities);
  const models = deferred<Awaited<ReturnType<typeof refresh>>>();
  refresh.mockReturnValueOnce(models.promise);
  send.mockClear();
  await click('检查连接');
  await confirm('检查连接');
  expect(useToasts().items).toHaveLength(0);
  models.reject(new Error());
  await flushPromises();
  expect(panel().text()).toContain('读取失败');
  expect(useToasts().items).toHaveLength(0);
  await click('刷新');
  expect(panel().text()).not.toContain('读取失败');
  expect(send.mock.calls.filter(([path]) => path === '/api/v1/connection/codex/check')).toHaveLength(1);
});

it('停用 Harness 撤下编辑与执行入口，保留本人断开功能', async () => {
  const { initialRevision, api, owner, policy, openPanel, setCaps } = await setup('antigravity');
  await api.create(initialRevision, '仅本人', { kind: 'gemini_key', key: crypto.randomUUID() });
  await openPanel();
  await click('添加连接');
  await select().setValue('gemini_key');
  const input = secret();
  await input.setValue(crypto.randomUUID());
  await owner.admin.setHarness('antigravity', policy.revision, false);
  setCaps([], false);
  await flushPromises();
  expect(input.element.value).toBe('');
  expect(
    panel()
      .findAll('button')
      .map((item) => item.text())
      .join(' '),
  ).not.toMatch(/添加连接|检查连接|重新授权|替换连接/);
  expect(panel().text()).not.toMatch(/全局启用|为我启用/);
  expect(panel().get('[aria-label^="启用 "]').attributes('aria-checked')).toBe('false');
  await click('断开连接');
  await confirm('断开连接');
  expect(panel().find('article').exists()).toBe(false);
});

it.each([true, false])(
  '旧 DeepSeek 订阅只能由本人在本机重新登录，登录入口可用 %s',
  async (local) => {
    const { initialRevision, api, auth, openPanel } = await setup('dsh');
    const page = await api.create(initialRevision, '旧订阅', {
      kind: 'api_key',
      key: crypto.randomUUID(),
    });
    page.login_supported = local;
    Object.assign(page.connections[0], {
      kind: 'account',
      method: 'oauth',
      needs_reauth: true,
      error: 'LOGIN_REQUIRED',
    });
    vi.spyOn(auth.client, 'personalPage').mockResolvedValueOnce(page);
    await openPanel();
    expect(panel().text()).toContain('在运行 Curio 的电脑上重新登录 DeepSeek 账号');
    expect(panel().text()).not.toContain('检查连接');
    expect(panel().text()).not.toContain('允许跨设备使用');
    await click(local ? '重新授权' : '替换连接');
    expect(panel().get('form').text().includes('登录 DeepSeek 账号')).toBe(local);
    if (local) expect(select().element.value).toBe('login');
  },
);

it.each(['local', 'public'] as const)('本人在 %s 入口可直接启用已停用的连接', async (entry) => {
  const { initialRevision, api, auth, openPanel } = await setup('opencode', entry);
  const created = await api.create(initialRevision, '个人连接', { kind: 'free' });
  const paused = await api.update(created.connections[0], { enabled: false });
  vi.spyOn(auth.client, 'personalPage').mockResolvedValueOnce(paused);
  await openPanel();
  expect(panel().text()).toContain('已停用');
  await click('管理连接');
  expect(panel().text()).toContain('断开连接');
  expect(panel().text()).not.toContain('检查连接');
  expect(panel().text()).not.toContain('允许跨设备使用');
  await click('启用连接');
  await confirm('启用连接');
  expect(panel().text()).toContain('请点一下「检查连接」');
  expect(panel().text()).toContain('停用连接');
});

it.each([
  ['antigravity', true],
  ['antigravity', false],
  ['dsh', true],
  ['dsh', false],
] as const)('%s 未验证模型首次验证，示例附件读取器就绪 %s', async (harness, ready) => {
  const { initialRevision, api, auth, openPanel, setCaps, settings, send } = await setup(harness);
  const page = await api.create(initialRevision, '我的连接', {
    kind: harness === 'dsh' ? 'api_key' : 'gemini_key',
    key: crypto.randomUUID(),
  });
  const item = page.connections[0];
  expect(item.verified).toBe(false);
  page.reader_ready = ready;
  vi.spyOn(auth.client, 'personalPage').mockResolvedValueOnce(page);
  settings.globalSettings.search_enabled = false;
  setCaps([sample(item.id)]);
  await openPanel();
  const label = harness === 'dsh' ? '测试模型' : '测试能力';
  const button = panel()
    .findAll('button')
    .find((b) => b.text() === label);
  expect(button?.element.disabled).toBe(!ready && harness === 'antigravity');
  if (!ready && harness === 'antigravity') return;
  await click(label);
  const reader = panel()
    .findAll('label')
    .find((el) => el.text().startsWith('读附件'));
  const input = reader!.get<HTMLInputElement>('input').element;
  expect(input.disabled).toBe(!ready);
  expect(input.checked).toBe(ready);
  const requests = () => send.mock.calls.filter(([path]) => path.endsWith('/models/verify'));
  expect(requests()).toHaveLength(0);
  await click('开始测试');
  expect(requests()).toHaveLength(1);
  expect(JSON.parse(String(requests()[0][1].body))).toEqual({
    model: 'sample',
    confirmed: true,
    read: ready,
    search: false,
  });
});

it('收到同一模型的新能力快照后重读本人连接，读取器离线使待确认的样例验证失效', async () => {
  const { initialRevision, api, auth, openPanel, setCaps, settings, send } =
    await setup('antigravity');
  const page = await api.create(initialRevision, '我的连接', {
    kind: 'gemini_key',
    key: crypto.randomUUID(),
  });
  const models = [sample(page.connections[0].id)];
  const read = vi
    .spyOn(auth.client, 'personalPage')
    .mockResolvedValueOnce(page)
    .mockResolvedValueOnce({ ...page, reader_ready: false })
    .mockResolvedValueOnce(page);
  settings.globalSettings.search_enabled = false;
  setCaps(models);
  await openPanel();
  vi.mocked(settings.refreshCapabilities).mockClear();
  await click('测试能力');
  expect(panel().text()).toContain('开始测试');
  setCaps(models);
  await flushPromises();
  expect(panel().text()).not.toContain('开始测试');
  expect(
    panel().findAll('button').find((button) => button.text() === '测试能力')?.attributes('disabled'),
  ).toBeDefined();
  setCaps(models);
  await flushPromises();
  await click('测试能力');
  expect(panel().text()).toContain('开始测试');
  expect(read).toHaveBeenCalledTimes(3);
  expect(settings.refreshCapabilities).not.toHaveBeenCalled();
  expect(send.mock.calls.some(([path]) => path.endsWith('/models/verify'))).toBe(false);
});

it('公网直接使用本人的模型，测试模型仍需确认', async () => {
  const { initialRevision, api, auth, openPanel, setCaps, settings, send } = await setup(
    'dsh',
    'public',
  );
  const page = await api.create(initialRevision, '本人密钥', {
    kind: 'api_key',
    key: crypto.randomUUID(),
  });
  const item = page.connections[0];
  const read = vi.spyOn(auth.client, 'personalPage').mockResolvedValueOnce(page);
  const model: ModelCapability = {
    id: 'opaque',
    connection_id: item.id,
    connection_label: item.alias,
    label: '学习模型',
    default_effort: 'high',
    native_id: 'native',
    source: 'api_key',
    available: true,
    supports_effort: true,
    efforts: [{ label: '深入', value: 'high' }],
  };
  setCaps([model, { ...model, id: 'other', label: '不可用连接', connection_id: 'other' }]);
  await openPanel();
  expect(panel().text()).not.toContain('不可用连接');
  expect(panel().text()).not.toContain('允许跨设备使用');
  expect(read).toHaveBeenCalledTimes(1);
  const patch = vi.spyOn(settings, 'savePreferences').mockResolvedValue();
  await panel().get('[aria-label="默认模型"]').trigger('click');
  expect(panel().text()).not.toContain('不可用连接');
  await panel().get('[data-testid="model-option-opaque"]').trigger('click');
  expect(patch).toHaveBeenCalledWith({
    harness_preferences: { dsh: { default: { model: 'opaque', effort: 'high' } } },
  });
  await click('测试模型');
  expect(send.mock.calls.some(([path]) => path.endsWith('/models/verify'))).toBe(false);
  await click('开始测试');
  const calls = send.mock.calls.filter(([path]) => path.endsWith('/models/verify'));
  expect(calls).toHaveLength(1);
  expect(JSON.parse(String(calls[0][1].body))).toMatchObject({ model: 'opaque', confirmed: true });
  expect(new Headers(calls[0][1].headers).get('If-Match')).toBe('"' + item.revision + '"');
});

it.each([
  ['UNSUPPORTED_REGION', '当前网络所在地区暂不支持'],
  ['PROXY_UNAVAILABLE', '代理连接失败'],
  [null, '授权未完成，请重新登录'],
  ['untrusted-detail', '授权未完成，请重新登录'],
] as const)('Codex 发码前明确显示进度，失败时只展示已知原因 %s', async (reason, text) => {
  const { openPanel, send, auth } = await setup('codex');
  await openPanel();
  const page = await auth.client.personalPage('codex');
  const login = {
    login_id: crypto.randomUUID(),
    state: 'pending',
    expires_at: new Date(Date.now() + 300000).toISOString(),
    device_code: null,
    url: null,
    masked_identity: null,
    failure_reason: null,
  };
  await click('添加连接');
  await click('改用设备码登录');
  await submit();
  send.mockResolvedValueOnce(Response.json({ ...page, login }));
  await confirm('开始授权');
  expect(panel().text()).toContain('正在获取设备码和授权链接');
  send.mockResolvedValueOnce(
    Response.json({ ...page, login: { ...login, state: 'failed', failure_reason: reason } }),
  );
  await click('刷新授权状态');
  expect(panel().text()).toContain(text);
  expect(panel().text()).not.toContain('untrusted-detail');
  expect(panel().find('a,code').exists()).toBe(false);
  expect(send.mock.calls.filter(([path]) => path.endsWith('/login/start'))).toHaveLength(1);
});

it('切后台移除设备码，恢复时仍是原事务，离开页面时撤销在途轮询', async () => {
  const { openPanel, send, auth } = await setup('codex');
  const wrapper = await openPanel();
  await click('添加连接');
  await submit();
  await confirm('开始授权');
  expect(panel().text()).toContain('已自动改用设备码登录');
  expect(panel().text()).toContain('切勿把设备码发给任何人');
  expect(panel().get('code').text()).toBe('DEMO');
  auth.masked = true;
  await flushPromises();
  expect(panel().find('a').exists()).toBe(false);
  expect(panel().get('code').text()).toBe('DEMO');
  auth.masked = false;
  await flushPromises();
  expect(panel().get('code').text()).toBe('DEMO');
  let finish!: (response: Response) => void;
  send.mockImplementationOnce(
    () =>
      new Promise<Response>((resolve) => {
        finish = resolve;
      }),
  );
  await click('刷新授权状态');
  const id = JSON.parse(String(send.mock.lastCall![1].body)).login_id;
  wrapper.unmount();
  await flushPromises();
  const cancels = send.mock.calls.filter(([path]) => path.endsWith('/login/cancel'));
  expect(cancels).toHaveLength(1);
  expect(JSON.parse(String(cancels[0][1].body))).toEqual({ login_id: id });
  finish(Response.json({ harness_id: 'codex', login: { login_id: id, state: 'complete' } }));
  await flushPromises();
  expect(body().text()).not.toContain('登录成功');
  expect((await auth.client.personalPage('codex')).connections).toEqual([]);
});

it('清除撤权账户的额度，拒绝旧连接迟到快照，保留同名模型的另一个本人连接', async () => {
  await setup('codex');
  const usage = useUsageStore();
  for (const harness of ['codex', 'dsh', 'opencode', 'antigravity']) {
    const value = (id: string) => ({
      pool_id: harness + ':' + id + ':model',
      seq: 1,
      five_hour_percent: 24,
      week_percent: 8,
    });
    usage.limitConnectionUsage(new Set([harness + ':a', harness + ':b']));
    usage.applyQuota(value('a'));
    usage.applyQuota(value('b'));
    expect(usage.quotaFor('branch', value('a').pool_id).five_hour_percent).toBe(24);
    usage.limitConnectionUsage(new Set([harness + ':b']));
    usage.applyQuota({ ...value('a'), seq: 5 });
    expect(usage.quotaFor('branch', value('a').pool_id).five_hour_percent).toBeNull();
    expect(usage.quotaFor('branch', value('b').pool_id).five_hour_percent).toBe(24);
  }
});

it('未填写名称时按授权方式给出不重名的建议，确认后才保存', async () => {
  const { initialRevision, api, openPanel, auth } = await setup('antigravity');
  await api.create(initialRevision, 'Gemini API Key', {
    kind: 'gemini_key',
    key: crypto.randomUUID(),
  });
  await openPanel();
  await click('添加连接');
  await select().setValue('gemini_key');
  const name = panel().get<HTMLInputElement>('input[type=text]');
  expect(name.element.required).toBe(false);
  expect(name.element.placeholder).toBe('Gemini API Key 2');
  await secret().setValue(crypto.randomUUID());
  await submit();
  expect(dialog().text()).toContain('Gemini API Key 2');
  expect((await auth.client.personalPage('antigravity')).connections).toHaveLength(1);
  await confirm('添加连接');
  expect((await auth.client.personalPage('antigravity')).connections.map((c) => c.alias)).toContain(
    'Gemini API Key 2',
  );
});

it.each(['公网', '内网'])('复制本机的%s服务连接，仅内网单独授权', async (scope) => {
  const intranet_token = scope === '内网' ? 'b'.repeat(64) : null;
  const { auth, send, openPanel } = await setup('opencode');
  const page = await auth.client.personalPage('opencode');
  await openPanel();
  const calls = () => send.mock.calls.filter(([url]) => url.includes('/local/'));
  expect(calls()).toHaveLength(0);
  const candidate_id = '123.' + 'a'.repeat(64);
  const base_url = 'https://api.example.org/v1';
  send.mockResolvedValueOnce(
    Response.json({
      revision: page.revision,
      items: [
        {
          candidate_id,
          name: 'gateway',
          base_url,
          models: 2,
          method: 'api_key',
          replace_id: null,
        },
      ],
    }),
  );
  expect(panel().text()).not.toContain('复制本机已有账号');
  await click('添加连接');
  expect(calls()).toHaveLength(0);
  const info = panel().get('button[aria-label="复制本机已有账号说明"]');
  expect(info.attributes('aria-description')).toMatch(/独立连接.*自动同步本机/);
  await click('复制本机已有账号');
  const picker = panel().get('[aria-label="复制本机已有账号"]');
  expect(picker.text()).toContain('2 个模型');
  if (intranet_token) {
    const privateText = crypto.randomUUID();
    send.mockResolvedValueOnce(
      Response.json({ code: 'ENDPOINT_DNS_FAILED', message: privateText }, { status: 422 }),
    );
    await click('复制连接');
    expect(panel().get('[role="alert"]').text()).toContain('无法解析这个服务地址');
    expect(panel().text()).not.toContain(privateText);
  }
  send.mockClear();
  send.mockResolvedValueOnce(Response.json({ intranet_token }));
  await click('复制连接');
  expect(calls()[0][0]).toBe('/api/v1/connection/opencode/local/target');
  expect(JSON.parse(String(calls()[0][1].body))).toEqual({ candidate_id });
  expect(dialog().text()).toContain(base_url);
  if (intranet_token) {
    await confirm('允许使用内网服务地址');
    await click('复制连接');
  }
  expect(calls()).toHaveLength(1);
  expect(send.mock.calls.some(([url]) => url.endsWith('/endpoints'))).toBe(false);
  expect(dialog().text()).toContain('跨设备使用');
  send.mockResolvedValueOnce(Response.json(page));
  await confirm('复制连接');
  const [url, options] = calls()[1];
  expect(url).toBe('/api/v1/connection/opencode/local/confirm');
  expect(new Headers(options.headers).get('if-match')).toBe('"' + page.revision + '"');
  expect(JSON.parse(String(options.body))).toEqual(
    intranet_token ? { candidate_id, intranet_token } : { candidate_id },
  );
  if (intranet_token) expect(capture()).not.toContain(intranet_token);
  expect(capture()).not.toContain(candidate_id);
});

it('公网管理员不显示本机连接入口', async () => {
  const { openPanel } = await setup('codex', 'public');
  await openPanel();
  await click('添加连接');
  expect(panel().text()).not.toContain('复制本机已有账号');
});

it('重启后先显示能力响应中的只读摘要，独立复核后恢复当前数据和操作', async () => {
  const { send, settings, setCaps } = await setup('opencode');
  const caps = settings.accountCapabilities!;
  caps.native_enabled = true;
  caps.harnesses[0].reason = 'CATALOG_LOADING';
  caps.settings_previews = {
    opencode: {
      program: { version: '1.2.3', source: 'host', desktop: false },
      connections: [{ alias: '上次保存的连接', enabled: true, needs_reauth: false }],
      native: [{ alias: '上次的本机来源', state: 'ready', models: 1 }],
      models: [{ id: 'previous', label: '上次的模型', supports_effort: false, efforts: [] }],
    },
  };
  const resume = deferred<void>();
  const fetch = send.getMockImplementation()!;
  send.mockImplementation(async (url, init) => {
    await resume.promise;
    return fetch(url, init);
  });
  const view = mount(AccountHarnessPanel, {
    global: { plugins: [getActivePinia()!] },
    props: { harnessId: 'opencode' },
  });
  expect(view.text()).toContain('1.2.3');
  expect(view.text()).toContain('上次保存的连接');
  expect(view.text()).toContain('上次的本机来源');
  expect(view.text()).toContain('上次的模型');
  expect(view.find('.skeleton').exists()).toBe(false);
  expect(view.find('[role=switch]').exists()).toBe(false);
  expect(view.get<HTMLInputElement>('input[type=checkbox]').element.disabled).toBe(true);
  expect(settings.modelsFor('opencode')).toEqual([]);
  resume.resolve();
  await flushPromises();
  expect(view.text()).not.toMatch(/1\.2\.3|上次保存的连接|上次的本机来源/);
  expect(view.get<HTMLButtonElement>('[aria-label="启用 OpenCode"]').element.disabled).toBe(false);
  setCaps([{ ...sample('current'), native: true }]);
  await flushPromises();
  expect(view.text()).not.toContain('上次的模型');
  expect(view.text()).toContain('新模型');
});

it('轮流切换 Harness 时复用在途请求和刚读到的三块内容，手动刷新仍读最新版本', async () => {
  const { initialRevision, api, send, setCaps, settings } = await setup('opencode');
  const page = await api.create(initialRevision, '已有连接', { kind: 'free' });
  setCaps([sample(page.connections[0].id)]);
  settings.accountCapabilities!.harnesses.push(mockHarness('codex'));
  const personal = deferred<Response>();
  const check = deferred<Response>();
  const fetch = send.getMockImplementation()!;
  const version = (v: string) => ({
    current: { opencode: { version: v, managed: true } },
    readiness: 'ready', recommended: {}, previous: {}, installation: { stage: 'idle' },
  });
  const listing = {
    items: [{ id: 'local', alias: '本机订阅', state: 'ready', models: 1 }],
    unsupported: 0, program_changed: false, components: [], approval: null,
  };
  send.mockClear();
  send.mockImplementation((url, init) => {
    if (url.endsWith('/connection/opencode')) return personal.promise;
    if (url.endsWith('/opencode/versions')) return Promise.resolve(Response.json(version('1.2.3')));
    if (url.endsWith('/opencode/versions/check')) return check.promise;
    if (url.endsWith('/opencode/native')) {
      return Promise.resolve(Response.json({ mode: { enabled: true, revision: 1 }, listing }));
    }
    return fetch(url, init);
  });
  const open = async (harnessId: string) => {
    const view = mount(AccountHarnessPanel, {
      global: { plugins: [getActivePinia()!] },
      props: { harnessId },
    });
    expect(view.find('.skeleton').exists()).toBe(false);
    await flushPromises();
    return view;
  };
  const wrapper = await open('opencode');
  expect(wrapper.find('.skeleton').exists()).toBe(false);
  expect(wrapper.text()).toContain('1.2.3');
  expect(wrapper.text()).toContain('本机订阅');
  expect(wrapper.text()).toContain('新模型');
  wrapper.unmount();
  const other = await open('codex');
  expect(other.text()).not.toMatch(/1\.2\.3|本机订阅|新模型/);
  personal.resolve(Response.json(page));
  await flushPromises();
  expect(other.text()).not.toContain('已有连接');
  other.unmount();
  const second = await open('opencode');
  expect(second.find('.skeleton').exists()).toBe(false);
  expect(second.text()).toContain('本机订阅');
  check.resolve(Response.json(version('1.2.4')));
  await flushPromises();
  expect(second.text()).toContain('1.2.4');
  second.unmount();
  const third = await open('opencode');
  expect(third.text()).toContain('已有连接');
  expect(third.text()).toContain('1.2.4');
  expect(third.text()).toContain('新模型');
  const reads = () => send.mock.calls.filter(([url]) => url.includes('/opencode'));
  expect(reads().some(([url]) => url.endsWith('/native/refresh'))).toBe(false);
  expect(new Set(reads().map(([url]) => url)).size).toBe(reads().length);
  send.mockImplementation((url, init) => url.endsWith('/opencode/versions')
    ? Promise.resolve(Response.json(version('1.2.5'))) : fetch(url, init));
  await third.get('[aria-label="刷新设置"]').trigger('click');
  await flushPromises();
  expect(third.text()).toContain('1.2.5');
  third.unmount();

  // Expired results are still visible while the next background request is pending.
  vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 6000);
  const delayed = deferred<Response>();
  send.mockImplementation((url, init) =>
    url.endsWith('/opencode/versions') ? delayed.promise : fetch(url, init),
  );
  const fourth = await open('opencode');
  expect(fourth.text()).toContain('1.2.5');
  delayed.resolve(Response.json({ code: 'SERVICE_UNAVAILABLE' }, { status: 503 }));
  await flushPromises();
  expect(fourth.text()).toContain('1.2.5');
  expect(fourth.find('.skeleton').exists()).toBe(false);
});

it('重开 Harness 设置先显示已有连接和本机来源，后台复核后替换', async () => {
  const { initialRevision, api, auth, send, openPanel } = await setup('opencode');
  await api.create(initialRevision, '已有连接', { kind: 'free' });
  const listing: NativeListing = {
    items: [{ id: crypto.randomUUID(), alias: '已有本机来源', origin: 'local', state: 'ready', models: 2 }],
    unsupported: 0,
    program_changed: false,
    components: [],
    approval: null,
  };
  const fetch = send.getMockImplementation()!;
  const mode = await auth.client.admin.nativeMode();
  send.mockImplementation((url, init) =>
    url.endsWith('/opencode/native') ? Promise.resolve(Response.json({ mode, listing })) : fetch(url, init),
  );
  const first = await openPanel();
  expect(panel().text()).toContain('共 2 条连接');
  first.unmount();

  vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 6000);
  const page = await auth.client.personalPage('opencode');
  const personal = deferred<Response>();
  const native = deferred<Response>();
  let nativeReads = 0;
  send.mockImplementation((url, init) => {
    if (url.endsWith('/connection/opencode')) return personal.promise;
    if (url.endsWith('/opencode/native')) {
      if (++nativeReads === 1) return native.promise;
      return Promise.resolve(Response.json({ mode, listing: { ...listing, items: [] } }));
    }
    return fetch(url, init);
  });
  await openPanel();
  expect(panel().text()).toContain('已有连接');
  expect(panel().text()).toContain('已有本机来源');
  expect(panel().text()).toContain('共 2 条连接');
  expect(panel().find('.skeleton').exists()).toBe(false);
  expect(panel().get<HTMLButtonElement>('[aria-label="启用 OpenCode"]').element.disabled).toBe(false);
  expect(panel().get<HTMLButtonElement>('[aria-label="使用 已有本机来源"]').element.disabled).toBe(false);
  expect(panel().get<HTMLButtonElement>('[aria-label="刷新设置"]').element.disabled).toBe(false);
  const rescan = panel().findAll('button').find((button) => button.text() === '重新扫描本机账号');
  expect(rescan?.element.disabled).toBe(false);

  personal.resolve(Response.json({ ...page, revision: page.revision + 1, connections: [] }));
  await flushPromises();
  expect(panel().text()).not.toContain('已有连接');
  expect(panel().text()).toContain('已有本机来源');
  native.resolve(Response.json({ code: 'SERVICE_UNAVAILABLE' }, { status: 503 }));
  await flushPromises();
  expect(panel().text()).toContain('已有本机来源');
  expect(panel().text()).not.toContain('读取失败');
  await vi.waitFor(() => expect(panel().text()).not.toContain('已有本机来源'));
});

it.each<Adapter>(['codex', 'opencode', 'antigravity', 'dsh'])(
  '%s 首次挂载先显示数据库摘要，手动重新扫描后更新',
  async (harness) => {
    const { openPanel, send, settings } = await setup(harness);
    const scan = deferred<Response>();
    vi.mocked(settings.refreshCapabilities).mockClear();
    const listing: NativeListing = {
      items: [{ id: 'previous', alias: '上次扫描账号', origin: 'local', state: 'ready', models: 2 }],
      unsupported: 0,
      program_changed: false,
      components: [],
      approval: null,
    };
    const fetch = send.getMockImplementation()!;
    send.mockImplementation((url, init) => {
      if (url.endsWith('/' + harness + '/native/refresh')) return scan.promise;
      if (url.endsWith('/' + harness + '/native')) {
        return Promise.resolve(Response.json({ mode: { enabled: true, revision: 1 }, listing }));
      }
      return fetch(url, init);
    });

    await openPanel();
    expect(panel().text()).toContain('上次扫描账号');
    expect(panel().text()).toContain('共 1 条连接');
    expect(panel().find('.skeleton').exists()).toBe(false);
    expect(send.mock.calls.some(([url]) => url.endsWith('/native/refresh'))).toBe(false);
    expect(settings.refreshCapabilities).not.toHaveBeenCalled();
    await click('重新扫描本机账号');
    scan.resolve(Response.json({ ...listing, items: [] }));
    await flushPromises();
    expect(panel().text()).not.toContain('上次扫描账号');
    expect(settings.refreshCapabilities).toHaveBeenCalledOnce();
  },
);

it('Antigravity 停用本机来源后读取新快照，不额外扫描', async () => {
  const { openPanel, send } = await setup('antigravity');
  const listing: NativeListing = {
    items: [{ id: 'google', alias: 'Google 订阅', origin: 'google', state: 'ready', models: 8 }],
    unsupported: 0,
    program_changed: false,
    components: [],
    approval: null,
  };
  const disabled: NativeListing = {
    ...listing,
    items: [{ ...listing.items[0], state: 'off' }],
  };
  const fetch = send.getMockImplementation()!;
  let current = listing;
  let scans = 0;
  send.mockImplementation((url, init) => {
    if (url.endsWith('/antigravity/native')) {
      return Promise.resolve(Response.json({ mode: { enabled: true, revision: 1 }, listing: current }));
    }
    if (url.endsWith('/antigravity/native/refresh')) {
      scans++;
      if (JSON.parse(String(init.body)).origin === 'google') current = disabled;
      return Promise.resolve(Response.json(current));
    }
    return fetch(url, init);
  });

  await openPanel();
  const toggle = () => panel().get<HTMLButtonElement>('[aria-label="使用 Google 订阅"]');
  expect(toggle().element.disabled).toBe(false);
  expect(toggle().attributes('aria-checked')).toBe('true');
  await toggle().trigger('click');
  await flushPromises();
  expect(toggle().attributes('aria-checked')).toBe('false');
  expect(toggle().element.disabled).toBe(false);

  expect(scans).toBe(1);
  expect(toggle().attributes('aria-checked')).toBe('false');
});

it('Antigravity 自动同步本机订阅并显示模型数量，保留独立 Google 登录入口', async () => {
  const { auth, send, openPanel } = await setup('antigravity');
  const mode = await auth.client.admin.nativeMode();
  await openPanel();
  send.mockResolvedValueOnce(Response.json({ mode, listing: null })).mockResolvedValueOnce(
    Response.json({
      items: [{ id: crypto.randomUUID(), alias: 'Google 订阅', origin: 'google', state: 'ready', models: 2 }],
      unsupported: 0,
      program_changed: false,
      components: [],
      approval: null,
    }),
  );
  await click('重新扫描本机账号');
  expect(panel().find('[aria-label="本机原生复用"]').exists()).toBe(false);
  const source = panel().get('[aria-label="使用 Google 订阅"]');
  expect(source.attributes('aria-checked')).toBe('true');
  expect(source.element.closest('article')?.textContent).toContain('自动同步本机');
  expect(panel().text()).toContain('2 个模型');
  expect(panel().text()).not.toContain('暂不支持');
  expect(panel().text()).not.toContain('单独授权');
  await source.trigger('click');
  await flushPromises();
  expect(send.mock.calls.some(([url, init]) =>
    url.endsWith('/antigravity/native/refresh') &&
    JSON.parse(String(init.body)).origin === 'google' &&
    !JSON.parse(String(init.body)).enabled,
  )).toBe(true);
  expect((await auth.client.admin.nativeMode()).enabled).toBe(true);
  expect(body().find('[role="dialog"]').exists()).toBe(false);
  await click('添加连接');
  expect(select().element.value).toBe('login');
});

it('旧版停用本机来源后，刷新前须明确同意恢复自动发现', async () => {
  const { openPanel, send, auth } = await setup('opencode', 'public');
  await auth.client.admin.setNativeMode(false, 1);
  await openPanel();
  expect(panel().find('[aria-label="本机原生复用"]').exists()).toBe(false);
  await click('重新扫描本机账号');
  expect((await auth.client.admin.nativeMode()).enabled).toBe(false);
  await confirm('开启同步本机账号');
  expect((await auth.client.admin.nativeMode()).enabled).toBe(true);
  expect(send.mock.calls.some(([url]) => url.endsWith('/opencode/native/refresh'))).toBe(true);
});
