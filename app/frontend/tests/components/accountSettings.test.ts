import { mobileViewport } from '../mobileViewport';
/// <reference types="vitest/jsdom" />
// @vitest-environment-options {"url":"https://localhost:8000/"}
import { webcrypto } from 'node:crypto';
import { deferred } from '../workspaceFixture';
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { IdentityClient } from '@/api/auth';
import { mockHarness } from '@/api/mock/accountHarness';
import { MockIdentityServer } from '@/api/mock/identity';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import type { SettingsTarget } from '@/composables/useSettingsNavigation';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import nuaa from '@/assets/icons/providers/nuaa.svg';

const pwd = crypto.randomUUID();
const login = { password: pwd, remember: true };
const pair = { password: pwd, password_confirm: pwd };
const body = () => new DOMWrapper(document.body);
const page = () => body().get('[data-testid="settings-page"]');
const dialog = () => body().findAll('[role="dialog"]').at(-1)!;
const click = async (label: string, scope = page()) => {
  const target = scope.findAll('button').find((el) => el.text() === label);
  expect(target, label).toBeDefined();
  expect(target!.element.disabled, label).toBe(false);
  target!.element.click();
  await flushPromises();
};
async function confirm(label: string) {
  expect(dialog().attributes('aria-label')).toBe(label);
  await click(label, dialog());
  await flushPromises();
}
const toggle = async (label: string) => {
  await page()
    .get('[role="switch"][aria-label="' + label + '"]')
    .trigger('click');
  await flushPromises();
};
async function show(target?: SettingsTarget) {
  const wrapper = mount(SettingsModal, {
    attachTo: document.body,
    global: { plugins: [getActivePinia()!] },
    props: { open: true, connectionTarget: target },
  });
  await flushPromises();
  return wrapper;
}
async function fixture(entry: 'local' | 'public' = 'local') {
  let t = Date.now();
  const server = new MockIdentityServer(() => t);
  const admin = new IdentityClient(server.browser());
  await admin.check();
  await admin.setup(pair);
  await admin.check();
  await admin.login(login);
  if (entry === 'public') {
    await admin.admin.domains({ previous: [], domains: ['site.example.invalid'] });
    await admin.admin.setNetwork(1, true);
  }
  const jar = server.browser(entry);
  const send = vi.fn(jar);
  vi.stubGlobal('fetch', send);
  const auth = useAuthStore();
  await auth.check();
  await auth.client.login(login);
  send.mockClear();
  return {
    auth,
    admin,
    send,
    jar,
    server,
    advance: () => {
      t += 301000;
    },
  };
}
enableAutoUnmount(afterEach);
beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.stubGlobal('crypto', webcrypto);
  vi.stubGlobal('innerWidth', 1280);
  setActivePinia(createPinia());
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
it('体验区只能看到脱敏预览，不能读取真实站点设置', async () => {
  const { send, auth } = await fixture('public');
  if (auth.view?.state !== 'authenticated') throw Error('missing session');
  auth.view.user = { id: crypto.randomUUID(), email: '', role: 'demo' };
  auth.view.permissions = ['workspace', 'demo.preview'];
  await show('demo');
  expect(page().get('h2').text()).toBe('体验模式');
  expect(page().text()).not.toContain('Harness 版本验收');
  expect(page().text()).not.toMatch(/邀请码|用户管理|普通用户|沙箱/);
  await vi.waitFor(() =>
    expect(
      page().get('[role="switch"][aria-label="体验模式"]').attributes('disabled'),
    ).toBeDefined(),
  );
  await click('本地访问密码');
  expect(page().text()).toContain('体验用户');
  expect(page().text()).not.toContain('邮箱');
  expect(page().findAll('button').some((b) => b.text() === '安全')).toBe(false);
  expect(send).not.toHaveBeenCalled();
});
it.each(['production', 'mock'])('%s 模式下管理员可管理程序，隐藏版本验收', async (mode) => {
  vi.stubGlobal('__RUN_MODE__', mode);
  await fixture();
  useSettingsStore().accountCapabilities = { harnesses: [mockHarness('opencode')] };
  await show();
  const nav = page().get('nav');
  expect(nav.text()).toContain('OpenCode');
  expect(nav.text()).not.toContain('Harness 版本验收');
});
it('管理员从独立分类切换验收程序，折叠 Harness 设置不影响入口', async () => {
  vi.stubGlobal('__RUN_MODE__', 'development');
  const { send } = await fixture('public');
  useSettingsStore().accountCapabilities = {
    harnesses: [mockHarness('antigravity'), mockHarness('opencode')],
  };
  await show();
  await click('Harness 设置');
  await click('Harness 版本验收');
  await vi.waitFor(() => expect(page().text()).toContain('检测并验收新版'));
  const group = page().get('[aria-label="选择验收程序"]');
  await click('OpenCode', group);
  await vi.waitFor(() => expect(page().text()).toContain('OpenCode · 版本验收'));
  expect(send.mock.calls.map(([path]) => path)).toEqual([
    '/api/v1/connection/antigravity/versions',
    '/api/v1/connection/opencode/versions',
  ]);
  expect(page().text()).not.toMatch(/全局启用|选择已有程序/);
  send.mockClear();
  const batch = {
    id: 'batch',
    revision: 1,
    state: 'running',
    created_at: Date.now() / 1000,
    items: ['antigravity', 'opencode'].map((id) => ({
      id,
      harness_id: id,
      stage: 'queued',
      progress: { completed: 0, total: 6 },
    })),
  };
  const jobs = '/api/v1/admin/harness-qualifications/jobs';
  const tabs = () => page().get('[aria-label="选择验收程序"]');
  const selected = () => tabs().get('[aria-pressed="true"]').text();
  send.mockResolvedValueOnce(Response.json(batch, { status: 202 }));
  await click('一键验收全部', tabs());
  expect(send).toHaveBeenCalledTimes(1);
  const [path, request] = send.mock.calls[0];
  expect(path).toBe(jobs);
  expect(request?.method).toBe('POST');
  expect(JSON.parse(String(request?.body))).toMatchObject({ targets: 'all', force: false });
  expect(selected()).toBe('一键验收全部');
  expect(page().get('[aria-label="验收队列"]').text()).toContain('2 项排队中');
  // The server returns the same latest batch id for every participating Harness.
  send.mockResolvedValueOnce(
    Response.json({
      qualification: { job_id: batch.id, reason: 'unqualified', sources: [] },
    }),
  );
  await click('Antigravity', tabs());
  expect(selected()).toBe('Antigravity');
  expect(page().text()).toContain('Antigravity · 版本验收');
  expect(page().text()).toContain('指定版本验收');
  expect(page().text()).not.toMatch(/取消整批验收|OpenCode · 排队中/);
  await click('查看进度', page().get('[aria-label="验收队列"]'));
  expect(selected()).toBe('一键验收全部');
  expect(page().text()).toContain('取消整批验收');
  await click('OpenCode', tabs());
  expect(page().text()).toContain('OpenCode · 版本验收');
  await click('一键验收全部', tabs());
  send.mockResolvedValueOnce(
    Response.json(
      {
        ...batch,
        revision: 2,
        state: 'finished',
        items: batch.items.map((item) => ({ ...item, stage: 'cancelled' })),
      },
      { status: 202 },
    ),
  );
  await click('取消整批验收');
  expect(page().find('[aria-label="验收队列"]').exists()).toBe(false);
  await click('OpenCode', tabs());
  await click('一键验收全部', tabs());
  expect(page().text()).toContain('已取消');
  expect(send.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url]) => url)).toEqual(
    [jobs, jobs + '/batch/cancel'],
  );
});
it('恢复批量任务时可以切换程序，迟到的队列只更新进度', async () => {
  vi.stubGlobal('__RUN_MODE__', 'development');
  const { send, jar } = await fixture('public');
  useSettingsStore().accountCapabilities = {
    harnesses: [mockHarness('opencode'), mockHarness('codex')],
  };
  let finish!: (response: Response) => void;
  const previous = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  send.mockImplementation(async (path, init) => {
    if (path.endsWith('/jobs/previous')) return previous;
    const response = await jar(path, init);
    if (!path.endsWith('/versions')) return response;
    const data = await response.json();
    data.qualification.job_id = 'previous';
    return Response.json(data);
  });
  await show();
  await click('Harness 版本验收');
  await vi.waitFor(() => expect(page().text()).toContain('OpenCode · 版本验收'));
  await click('一键验收全部');
  await click('Codex', page().get('[aria-label="选择验收程序"]'));
  expect(page().text()).toContain('联合验收');
  finish(
    Response.json({
      id: 'previous',
      revision: 3,
      state: 'running',
      items: ['codex', 'opencode'].map((harness_id) => ({
        id: harness_id,
        harness_id,
        stage: 'queued',
        progress: { completed: 0, total: 6 },
      })),
    }),
  );
  await flushPromises();
  expect(page().text()).toContain('Codex · 版本验收');
  expect(page().find('[aria-label="验收队列"]').exists()).toBe(true);
  await click('一键验收全部');
  expect(page().text()).toContain('取消整批验收');
  expect(send.mock.calls.filter(([path]) => path.endsWith('/jobs/previous'))).toHaveLength(1);
  expect(send.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
});
it('本机设置按常用顺序展示分类并可查看操作记录', async () => {
  vi.stubGlobal('__RUN_MODE__', 'development');
  await fixture();
  useSettingsStore().accountCapabilities = { harnesses: [mockHarness('codex')] };
  await show();
  const navigation = page().get('nav[aria-label="设置分组"]');
  expect(navigation.findAll(':scope > div > button').map((button) => button.text())).toEqual([
    '外观与阅读',
    '模型与搜索',
    'API Key 管理',
    'Harness 设置',
    '导入项目',
    '输入与语音',
    '本地访问密码',
    '体验模式',
    '远程访问',
    '已归档内容',
    '备份与恢复',
    '登录与操作记录',
    'Harness 版本验收',
  ]);
  await click('登录与操作记录');
  await vi.waitFor(() => expect(page().text()).toContain('操作者'));
  expect(page().text()).not.toContain('邮箱');
});

it('手机独立体验入口读取授权，取消不写，修订冲突后不重发', async () => {
  mobileViewport(390);
  const { admin, auth, advance, send } = await fixture();
  if (auth.view?.state === 'authenticated')
    auth.view.session.reauth_until = new Date(0).toISOString();
  await show('demo');
  await vi.waitFor(() =>
    expect(page().get('[role="switch"][aria-label="体验模式"]').attributes('aria-checked')).toBe(
      'false',
    ),
  );
  expect(send.mock.calls.map(([url]) => url)).toEqual([
    '/api/v1/admin/demo',
    '/api/v1/settings/public-domains',
  ]);
  advance();
  await toggle('体验模式');
  expect(dialog().text()).toContain('完全信任的熟人');
  expect(dialog().text()).toContain('转发');
  expect(dialog().text()).toContain('共享');
  expect(dialog().text()).toContain('额度');
  expect(dialog().text()).toContain('隔离本机文件');
  await click('取消', dialog());
  await toggle('体验模式');
  expect(send.mock.calls.filter(([, opts]) => opts.method === 'PATCH')).toHaveLength(0);
  await admin.admin.setHarness('opencode', 1, false);
  await confirm('开启体验模式');
  expect(page().text()).toContain('页面信息刚有更新');
  expect(send.mock.calls.filter(([, opts]) => opts.method === 'PATCH')).toHaveLength(1);
  expect(send.mock.calls.some(([path]) => path.endsWith('/auth/reauth'))).toBe(false);
});

it('体验开启后丢失响应，只重读开关，不会重发或显示链接', async () => {
  const { send, jar, auth } = await fixture();
  await show('demo');
  await vi.waitFor(() =>
    expect(page().find('[role="switch"][aria-label="体验模式"]').exists()).toBe(true),
  );
  await toggle('体验模式');
  send.mockImplementationOnce(async (path, options) => {
    await jar(path, options);
    throw Error();
  });
  await confirm('开启体验模式');
  expect(auth.masked).toBe(true);
  await auth.check();
  await flushPromises();
  expect(page().text()).toContain('暂不确定操作是否成功');
  expect(page().get('[role="switch"][aria-label="体验模式"]').attributes('aria-checked')).toBe(
    'true',
  );
  expect(send.mock.calls.filter(([, opts]) => opts.method === 'PATCH')).toHaveLength(1);
  expect(body().html()).not.toContain('#demo=');
});
it('本机 HTTP 隐藏体验模式且不允许开启远程访问或编辑域名', async ({ onTestFinished }) => {
  const url = location.href;
  jsdom.reconfigure({ url: 'http://localhost:8000/' });
  onTestFinished(() => jsdom.reconfigure({ url }));
  const { send } = await fixture();
  await show('demo');
  expect(page().text()).not.toContain('体验模式');
  expect(send.mock.calls.some(([path]) => path.includes('/admin/demo'))).toBe(false);
  await click('远程访问');
  await vi.waitFor(() =>
    expect(page().get('[role="switch"][aria-label="允许远程访问"]').attributes('disabled')).toBeDefined(),
  );
  expect(page().find('#domain-draft').exists()).toBe(false);
  expect(send.mock.calls.some(([path]) => path.endsWith('/network'))).toBe(false);
});
it('本机管理员登记精确域名、开关公网和配置隧道端口', async () => {
  const { admin } = await fixture();
  await show();
  await click('远程访问');
  await vi.waitFor(() => expect(page().find('#domain-draft').exists()).toBe(true));
  await page().get('#domain-draft').setValue('*.example.invalid');
  await page().get('form').trigger('submit');
  expect(page().text()).toContain('请填写完整域名');
  await page().get('#domain-draft').setValue('HTTPS://Site.example.invalid/');
  await page().get('form').trigger('submit');
  await confirm('添加域名');
  await toggle('允许远程访问');
  await confirm('允许远程访问');
  expect((await admin.admin.network()).public_access_enabled).toBe(true);
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  await click('复制工作区地址');
  expect(writeText).toHaveBeenCalledWith('https://site.example.invalid/app');
  await click('删除');
  expect(dialog().text()).toContain('远程访问也会自动关闭');
  await confirm('删除域名');
  expect((await admin.admin.network()).public_access_enabled).toBe(false);
  await vi.waitFor(() => expect(page().find('#tunnel-port-draft').exists()).toBe(true));
  const portInput = page().get('#tunnel-port-draft');
  expect((portInput.element as HTMLInputElement).value).toBe('8001');
  await portInput.setValue('8000');
  await page().findAll('form')[1]!.trigger('submit');
  expect(page().get('#tunnel-port-error').text()).toContain('8000');
  await portInput.setValue('8001');
  await page().findAll('form')[1]!.trigger('submit');
  await confirm('保存转发端口');
  await vi.waitFor(() => expect(page().text()).toContain('待重启生效'));
  expect((await admin.admin.tunnelPort()).saved_port).toBe(8001);
  await click('关闭转发端口');
  await confirm('关闭转发端口');
  await vi.waitFor(async () => expect((await admin.admin.tunnelPort()).saved_port).toBe(null));
});
it('HTTP 免登录，在设置中设好本地访问密码，HTTPS 用同一密码访问原工作区', async () => {
  const server = new MockIdentityServer();
  vi.stubGlobal('fetch', server.browser('local', true));
  const auth = useAuthStore();
  await auth.check();
  if (auth.view?.state !== 'authenticated') throw Error('missing local session');
  const session = auth.view.session.id;
  await show('account');
  expect(page().text()).not.toContain('退出 Curio');
  const id = auth.view.user.id;
  await click('设置密码');
  expect(page().find('input[type=email]').exists()).toBe(false);
  for (const input of page().findAll('input[type=password]')) await input.setValue(pwd);
  await page().get('form').trigger('submit');
  await vi.waitFor(() => expect(page().text()).toContain('已设密码'));
  expect(auth.view.session.id).toBe(session);
  const https = new IdentityClient(server.browser());
  expect((await https.check()).setup_required).toBe(false);
  expect((await https.login(login)).user.id).toBe(id);
  await click('修改密码');
  expect(page().find('input[autocomplete=current-password]').exists()).toBe(true);
});

it('管理员跨端撤销和改密均无需原密码，保留注销警告', async () => {
  const { auth, admin, send, advance } = await fixture();
  advance();
  await show('account');
  await click('下线设备');
  await confirm('下线设备');
  expect((await admin.check()).state).toBe('anonymous');
  await click('退出 Curio');
  expect(dialog().text()).toContain('继续完成');
  await click('取消', dialog());
  await click('退出全部设备');
  expect(dialog().text()).toContain('正在生成的回答也会停止');
  await click('取消', dialog());
  await click('修改密码');
  await page().get('form').trigger('submit');
  expect(page().find('#account-password-0').exists()).toBe(false);
  expect(document.activeElement?.id).toBe('account-password-1');
  const changed = crypto.randomUUID();
  for (const i of [1, 2])
    await page()
      .get('#account-password-' + i)
      .setValue(changed);
  await page().get('form').trigger('submit');
  await confirm('确认修改密码');
  await vi.waitFor(() => expect(auth.view).toBeNull());
  const update = send.mock.calls.find(([path]) => path.endsWith('/auth/password'))!;
  expect(JSON.parse(String(update[1].body))).toEqual({
    password: changed,
    password_confirm: changed,
  });
});
function backup() {
  return {
    id: crypto.randomUUID(),
    created_at: new Date().toISOString(),
    schema_version: '0013',
    tree_count: 1,
    branch_count: 2,
    size_bytes: 1000,
    compatible: true,
  };
}
it.each([
  ['bundle_v2', 0, 0, '完整备份（不含附件）', true],
  ['bundle_v2', 2, 0, '完整备份（含附件）', false],
  ['bundle_v2', 2, 1, '完整备份（部分附件丢失）', false],
  ['bundle_v2', 2, 2, '完整备份（部分附件丢失）', true],
] as const)(
  '恢复 %s 共 %i 份附件缺失 %i 份，按实际内容提示覆盖后果',
  async (format, attachment_count, missing_count, label, clears) => {
    await fixture();
    useSettingsStore().backups = [{ ...backup(), format, attachment_count, missing_count }];
    await show();
    await click('备份与恢复');
    expect(page().text()).toContain(label);
    expect(page().text()).toContain(`${attachment_count} 个附件`);
    await click('恢复此备份');
    const detail = dialog().text();
    expect(detail).toContain(`${attachment_count} 个附件`);
    if (missing_count) expect(detail).toContain(`丢失 ${missing_count} 个`);
    expect(detail.includes('清空现有附件')).toBe(clears);
    await click('取消', dialog());
  },
);
it('管理员恢复本人备份确认后提交，取消不发送覆盖请求', async () => {
  const { auth } = await fixture('local');
  const settings = useSettingsStore();
  settings.backups = [backup()];
  const restore = vi.spyOn(settings, 'restoreBackup').mockResolvedValue(undefined);
  if (auth.view?.state === 'authenticated')
    auth.view.session.reauth_until = new Date(0).toISOString();
  await show();
  await click('备份与恢复');
  await click('恢复此备份');
  expect(dialog().attributes('aria-label')).toBe('恢复我的备份');
  await click('取消', dialog());
  expect(restore).not.toHaveBeenCalled();
  await click('恢复此备份');
  await vi.waitFor(() => expect(dialog().attributes('aria-label')).toBe('恢复我的备份'));
  expect(dialog().text()).toContain('登录状态、账号密钥和系统设置不受影响');
  expect(dialog().text()).toContain('附件数量未知');
  await click('确认覆盖恢复', dialog());
  expect(restore).toHaveBeenCalledWith(settings.backups[0].id);
});

it('设备列表读取失败时仍可退出当前设备', async () => {
  const { send, auth } = await fixture();
  send.mockResolvedValueOnce(Response.json({ code: 'SERVICE_UNAVAILABLE' }, { status: 503 }));
  await show('account');
  expect(page().get('[role="alert"]').text()).toContain('未能读取设备列表');
  await click('退出 Curio');
  await confirm('退出 Curio');
  await vi.waitFor(() => expect(auth.view).toBeNull());
});

it('体验模式独立开启，勾选已开放模型，关闭重开保留链接', async () => {
  const { admin } = await fixture();
  await show();
  await click('体验模式');
  await vi.waitFor(() => expect(page().find('[aria-label="允许体验 Codex"]').exists()).toBe(true));
  await page().get<HTMLInputElement>('[aria-label="允许体验 Codex"]').setValue(true);
  await flushPromises();
  const row = page()
    .findAll('label')
    .find((l) => l.text().includes('GPT-6 Luna'))!;
  expect(row.element.closest('[role="group"]')?.getAttribute('aria-label')).toContain('模拟连接');
  expect(row.text()).not.toContain('模拟连接');
  await row.get<HTMLInputElement>('input').setValue(true);
  await flushPromises();
  expect((await admin.admin.demo()).harnesses[0].available_count).toBe(1);
  await toggle('体验模式');
  await confirm('开启体验模式');
  const first = await admin.admin.demoLink();
  await row.get<HTMLInputElement>('input').setValue(false);
  await flushPromises();
  expect((await admin.admin.demo()).harnesses[0].available_count).toBe(0);
  expect(await admin.admin.policy()).toMatchObject({ demo_enabled: true });
  await toggle('体验模式');
  await confirm('关闭体验模式');
  expect((await admin.admin.demo()).enabled).toBe(false);
  await toggle('体验模式');
  await confirm('开启体验模式');
  expect((await admin.admin.demoLink()).url).toBe(first.url);
  await click('重新生成链接');
  await confirm('重新生成体验链接');
  expect((await admin.admin.demoLink()).url).not.toBe(first.url);
});

it('仅服务器授权的管理员可确认一次停止本机服务', async () => {
  const { auth, send, jar } = await fixture();
  await show('account');
  expect(page().text()).not.toContain('停止本机服务');

  const path = '/api/v1/admin/shutdown';
  send.mockImplementation(async (url, init) => {
    if (url === path) return Response.json({ status: 'stopping' }, { status: 202 });
    const response = await jar(url, init);
    if (url !== '/api/v1/auth/session') return response;
    const view = await response.json();
    return Response.json({ ...view, permissions: [...view.permissions, 'host.shutdown'] });
  });
  await auth.check();
  await flushPromises();
  const view = auth.view;
  if (view?.state !== 'authenticated') throw Error('missing session');
  const requests = () => send.mock.calls.filter(([url]) => url === path);

  await click('停止本机服务');
  await click('取消', dialog());
  expect(requests()).toHaveLength(0);

  await click('停止本机服务');
  await confirm('确认停止本机服务');
  expect(requests()).toHaveLength(1);
  const init = requests()[0]![1]!;
  expect(init.method).toBe('POST');
  expect(init.body).toBe('{}');
  expect(new Headers(init.headers).get('X-CSRF-Token')).toBe(view.csrf_token);
  expect(page().get('[role="status"]').text()).toBe('本机服务正在停止，可以关闭此页面。');
  const button = page()
    .findAll('button')
    .find((el) => el.text() === '停止本机服务');
  expect(button?.element.disabled).toBe(true);
  button?.element.click();
  expect(requests()).toHaveLength(1);
});

it.each([false, true])('体验模型勾选即时反馈并按修订依次写入，首笔冲突 %s', async (conflict) => {
  const { admin, send, jar } = await fixture();
  await show('demo');
  await page().get<HTMLInputElement>('[aria-label="允许体验 Codex"]').setValue(true);
  await flushPromises();

  const boxes = () =>
    page()
      .get('[role="group"][aria-label*="模拟连接"]')
      .findAll<HTMLInputElement>('input[type="checkbox"]')
      .map(({ element }) => element);
  const firstWrite = deferred<void>();
  const writes = () =>
    send.mock.calls.filter(([url, init]) => url.endsWith('/models') && init.method === 'PATCH');
  send.mockImplementationOnce(async (url, init) => {
    await firstWrite.promise;
    return jar(url, init);
  });

  const [first, second, third] = boxes();
  first.click();
  await flushPromises();
  expect(first.checked).toBe(true);
  expect(boxes().every((box) => !box.disabled)).toBe(true);
  second.click();
  third.click();
  third.click();
  await flushPromises();
  expect(boxes().map((box) => box.checked)).toEqual([true, true, false]);
  expect(writes()).toHaveLength(1);

  if (conflict) {
    const before = await admin.admin.demo();
    await admin.admin.setHarness('opencode', before.revision, false);
  }
  firstWrite.resolve();
  await flushPromises();

  expect(boxes().map((box) => box.checked)).toEqual(
    conflict ? [false, false, false] : [true, true, false],
  );
  expect(boxes()[0]).toBe(first);
  expect(writes()).toHaveLength(conflict ? 1 : 2);
  if (conflict) expect(page().get('[role="alert"]').text()).toContain('页面信息刚有更新');
  else {
    const secondWrite = writes()[1][1];
    const revision = (await admin.admin.demo()).revision - 1;
    expect(new Headers(secondWrite.headers).get('If-Match')).toBe(JSON.stringify(String(revision)));
    expect(JSON.parse(String(secondWrite.body)).catalog_revision).toBe(String(revision));
  }
});

it('API Key 管理按供应商勾选，部分失败只重试失败项，修改范围不回传 Key', async () => {
  const { auth } = await fixture();
  const settings = useSettingsStore();
  settings.accountCapabilities = { harnesses: ['codex', 'opencode', 'dsh'].map(mockHarness) };
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue(settings.accountCapabilities);
  await show();
  const nav = page().get('nav').text();
  expect(nav.indexOf('API Key 管理')).toBeLessThan(nav.indexOf('Harness 设置'));
  await click('API Key 管理');
  await vi.waitFor(() => expect(page().find('#managed-key').exists()).toBe(true));
  const targets = () => page().findAll('form button[aria-pressed]');
  expect(targets()).toHaveLength(0);
  await page().get('[aria-label="选择供应商"]').trigger('click');
  await page().get('[aria-label="搜索供应商"]').setValue('openai');
  const openai = page().get('[role="menuitem"]');
  const brand = openai.get<HTMLElement>('[data-brand-icon]').element;
  const model = mount(ModelIcon, { props: { model: 'GPT-4.1' } }).element as HTMLElement;
  expect(brand.style.width).toBe(model.style.width);
  expect(brand.style.height).toBe(model.style.height);
  expect(brand.style.getPropertyValue('--icon-light')).toContain('/providers/light/openai.svg');
  expect(brand.style.getPropertyValue('--icon-dark')).toContain('/providers/dark/openai.svg');
  await openai.trigger('click');
  expect(targets().map((t) => t.attributes('aria-pressed'))).toEqual(['true', 'true', 'true']);
  await targets()[1].trigger('click');
  const sample = crypto.randomUUID();
  await page().get('#managed-key').setValue(sample);
  const save = vi.spyOn(auth.client, 'changeApiKey').mockRejectedValueOnce(new Error());
  await click('配置');
  await vi.waitFor(() => expect(page().text()).toContain('重试失败项'));
  expect(save.mock.calls.map(([h]) => h)).toEqual(['codex', 'dsh']);
  await click('重试失败项');
  await vi.waitFor(() => expect(page().find('[aria-label="管理 OpenAI"]').exists()).toBe(true));
  await vi.waitFor(() =>
    expect((page().get('#managed-key').element as HTMLInputElement).value).toBe(''),
  );
  expect(save.mock.calls.map(([h]) => h)).toEqual(['codex', 'dsh', 'codex']);
  expect(JSON.stringify(getActivePinia()!.state.value)).not.toContain(sample);
  await page().get('[aria-label="管理 OpenAI"]').trigger('click');
  await click('修改应用范围');
  await targets()[1].trigger('click');
  await click('保存');
  expect(save.mock.calls.at(-1)?.[2]).toMatchObject({ source: { harness: 'codex' } });
  expect(save.mock.calls.at(-1)?.[2].key).toBeUndefined();
  await page().get('[aria-label="管理 OpenAI"]').trigger('click');
  await click('删除 API Key');
  await confirm('删除 API Key');
  await vi.waitFor(() => expect(page().find('[aria-label="管理 OpenAI"]').exists()).toBe(false));
});

it('本机 Key 可直接扩展到其他 Harness，不显示确认框或回传密钥', async () => {
  const { auth } = await fixture();
  const settings = useSettingsStore();
  settings.accountCapabilities = { harnesses: ['codex', 'opencode', 'dsh'].map(mockHarness) };
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue(settings.accountCapabilities);
  const snapshot = await auth.client.apiKeys();
  const local = {
    id: 'source',
    enabled: true,
    provider: 'openai',
    alias: 'OpenAI',
    revision: 2,
    origin: 'host',
    group: 'opaque',
    shareable: true,
    suffix: '8765',
  };
  const saved = { ...local, origin: null, id: 'saved', shareable: false };
  snapshot.harnesses.codex.entries = [local, saved];
  snapshot.harnesses.opencode.entries = [{ ...saved, enabled: false }];
  vi.spyOn(auth.client, 'apiKeys').mockResolvedValue(snapshot);
  const save = vi.spyOn(auth.client, 'changeApiKey').mockResolvedValue(snapshot.harnesses.dsh);
  await show();
  await click('API Key 管理');
  await vi.waitFor(() => expect(page().findAll('[aria-label="管理 OpenAI"]')).toHaveLength(1));
  const cells = page().get('table[aria-label="已配置的 API Key"] tbody tr').findAll('td');
  expect(cells.map((cell) => cell.text())).toEqual(['OpenAI', '•••• 8765', '']);
  expect(cells[2].findAll('button[title]').map((b) => b.attributes('title'))).toEqual(['Codex']);
  expect(cells[0].find('[data-brand-icon]').exists()).toBe(true);
  const before = body().findAll('[role="dialog"]').length;
  await page().get('[aria-label="管理 OpenAI"]').trigger('click');
  await click('修改应用范围');
  await page().findAll('form button[aria-pressed]')[2].trigger('click');
  await click('保存');
  expect(save).toHaveBeenCalledExactlyOnceWith('dsh', 1, {
    provider: 'openai',
    source: { harness: 'codex', id: 'source', native: true, revision: 2, group: 'opaque' },
  });
  expect(body().findAll('[role="dialog"]')).toHaveLength(before);
});

it('自定义服务按协议匹配目标，读取失败可保留 Key 并只为失败项补填模型', async () => {
  const { auth, send } = await fixture();
  const settings = useSettingsStore();
  settings.accountCapabilities = { harnesses: ['codex', 'opencode', 'dsh'].map(mockHarness) };
  vi.spyOn(settings, 'refreshCapabilities').mockResolvedValue(settings.accountCapabilities);
  const save = vi.spyOn(auth.client, 'changeApiKey');
  await show();
  await click('API Key 管理');
  await vi.waitFor(() => expect(page().find('#managed-key').exists()).toBe(true));
  await page().get('[aria-label="选择供应商"]').trigger('click');
  expect(page().findAll('[role="menuitem"]').at(-1)?.text()).toBe('自定义服务');
  await page().get('[aria-label="搜索供应商"]').setValue('自定义');
  await page().get('[role="menuitem"]').trigger('click');
  const targets = () => page().findAll('form button[aria-pressed]');
  const address = () => page().get<HTMLInputElement>('#key-service-url');
  const key = () => page().get<HTMLInputElement>('#managed-key');
  const protocol = () => page().get<HTMLSelectElement>('#key-protocol');
  const submit = () => page().get<HTMLButtonElement>('form button[type="submit"]');
  const base = 'https://API.NUAA.edu.cn/v1';
  const iconSource = (el: HTMLElement) => el.style.getPropertyValue('--icon-light');
  const icon = () => page().get<HTMLElement>('[aria-label="选择供应商"] [data-brand-icon]').element;
  const sample = crypto.randomUUID();
  expect(targets().map((t) => t.attributes('aria-pressed'))).toEqual(['true', 'true']);
  await address().setValue('http://localhost');
  await key().setValue(sample);
  expect(submit().element.disabled).toBe(true);
  await address().setValue('https://nuaa.example.org');
  expect(iconSource(icon())).toContain('/providers/light/custom.svg');
  await address().setValue('https://example.edu.cn');
  expect(iconSource(icon())).toContain('/providers/light/custom.svg');
  await address().setValue(base + '/');
  expect(iconSource(icon())).toBe(`url(${nuaa})`);
  expect(key().element.value).toBe('');
  await key().setValue(sample);
  expect(save).not.toHaveBeenCalled();
  send.mockResolvedValueOnce(Response.json({ code: 'CUSTOM_MODELS_UNAVAILABLE' }, { status: 422 }));
  await click('配置');
  await vi.waitFor(() => expect(page().find('#key-model-id').exists()).toBe(true));
  const body = {
    provider: 'custom',
    key: sample,
    custom: { base_url: base, protocol: 'openai_chat' },
  };
  expect(save.mock.calls).toEqual([
    ['opencode', 1, body],
    ['dsh', 1, body],
  ]);
  expect(key().element.value).toBe(sample);
  expect(submit().element.disabled).toBe(true);
  expect(targets().map((t) => t.attributes('aria-pressed'))).toEqual(['true', 'false']);
  await page().get('#key-model-id').setValue('vendor/chat');
  await click('配置');
  await vi.waitFor(() => expect(page().find('#key-service-url').exists()).toBe(false));
  expect(
    page()
      .findAll<HTMLElement>('[data-brand-icon]')
      .map((item) => iconSource(item.element)),
  ).toContain(`url(${nuaa})`);
  expect(save).toHaveBeenCalledTimes(3);
  expect(save.mock.calls[2]).toEqual([
    'opencode',
    1,
    { ...body, custom: { ...body.custom, model_id: 'vendor/chat' } },
  ]);
  expect(key().element.value).toBe('');
  expect(JSON.stringify(getActivePinia()!.state.value)).not.toContain(sample);
  await page().get('[aria-label="选择供应商"]').trigger('click');
  await click('自定义服务');
  await address().setValue('https://provider.example.org');
  await key().setValue(sample);
  await protocol().setValue('anthropic_messages');
  expect(key().element.value).toBe('');
  expect(targets()).toHaveLength(1);
  expect(page().text()).toContain('https://provider.example.org/v1/messages');
  await key().setValue(sample);
  await click('配置');
  await vi.waitFor(() => expect(page().find('#key-service-url').exists()).toBe(false));
  expect(save).toHaveBeenCalledTimes(4);
  expect(save.mock.calls[3]).toEqual([
    'dsh',
    2,
    {
      ...body,
      custom: { base_url: 'https://provider.example.org', protocol: 'anthropic_messages' },
    },
  ]);
});
