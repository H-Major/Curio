import { webcrypto } from 'node:crypto';
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { h } from 'vue';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { IdentityClient } from '@/api/auth';
import { mockHarness } from '@/api/mock/accountHarness';
import { MockIdentityServer } from '@/api/mock/identity';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import type { SettingsTarget } from '@/composables/useSettingsNavigation';
import ReauthBoundary from '@/components/auth/ReauthBoundary.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';

const email = 'admin@example.invalid';
const member = 'learner@example.invalid';
const pwd = crypto.randomUUID();
const login = { email, password: pwd, remember: true };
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
async function submitEndpoint(value: string) {
  // Use the same input and submit events as the browser. A synthetic _vts
  // can predate the Vue listener after a wall-clock adjustment.
  const input = page().get<HTMLInputElement>('#endpoint-url').element;
  expect(input.disabled).toBe(false);
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await flushPromises();
  const submit = page().get<HTMLButtonElement>('button[type="submit"]').element;
  expect(submit.disabled).toBe(false);
  submit.click();
  await flushPromises();
}
const toggle = async (label: string) => {
  await page()
    .get('[role="switch"][aria-label="' + label + '"]')
    .trigger('click');
  await flushPromises();
};
async function show(target?: SettingsTarget) {
  const wrapper = mount(ReauthBoundary, {
    attachTo: document.body,
    global: { plugins: [getActivePinia()!] },
    slots: { default: () => h(SettingsModal, { open: true, connectionTarget: target }) },
  });
  await flushPromises();
  return wrapper;
}
async function fixture(entry: 'local' | 'public' = 'local', ordinary = false) {
  let t = Date.now();
  const server = new MockIdentityServer(() => t);
  const admin = new IdentityClient(server.browser());
  await admin.check();
  await admin.setup({ email, ...pair, setup_code: server.setupCode });
  await admin.check();
  await admin.login(login);
  if (entry === 'public') {
    await admin.admin.domains({ previous: [], domains: ['site.example.invalid'] });
    await admin.admin.setNetwork(1, true);
  }
  async function addUser() {
    const policy = await admin.admin.policy();
    if (!policy.user_access_enabled)
      await admin.admin.updatePolicy(policy.revision, { user_access_enabled: true });
    const invite = await admin.admin.invite();
    const user = new IdentityClient(server.browser());
    await user.check();
    await user.register({ email: member, ...pair, invite_code: invite.code });
  }
  if (ordinary) await addUser();
  const jar = server.browser(entry);
  const send = vi.fn(jar);
  vi.stubGlobal('fetch', send);
  const auth = useAuthStore();
  await auth.check();
  await auth.client.login({ ...login, email: ordinary ? member : email });
  send.mockClear();
  return {
    auth,
    admin,
    send,
    jar,
    server,
    addUser,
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
it('普通用户只读取个人设备，旧管理入口与越权定位均不可用', async () => {
  const { send } = await fixture('public', true);
  useSettingsStore().accountCapabilities = { harnesses: [mockHarness('antigravity')] };
  await show('security');
  expect(page().get('h2').text()).toBe('外观与阅读');
  expect(page().text()).not.toMatch(/局域网|公网访问|用户管理|安全日志|主机程序|Harness 版本验收/);
  await click('我的账号');
  expect(page().text()).toContain(member);
  expect(page().text()).toContain('当前设备');
  expect(send.mock.calls.map((args) => args[0])).toEqual(['/api/v1/auth/sessions']);
});
it('管理员从独立分类切换验收程序，折叠 Harness 设置不影响入口', async () => {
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
  expect(page().text()).not.toMatch(/全局启用|使用已有程序/);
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
it('本机管理员进入安全页直接看到沙箱组件和线路，只读取状态', async () => {
  const { send } = await fixture();
  await show('security');
  await vi.waitFor(() => expect(page().text()).toContain('切换下载线路'));
  expect(page().get('button[aria-label="沙箱"]').element.closest('details')).toBeNull();
  const check = page()
    .findAll('button')
    .find((el) => el.text() === '检测沙箱组件');
  expect(check?.element.closest('details')).toBeNull();
  expect(page().text()).toContain('检测沙箱组件');
  expect(page().text()).toContain('国内镜像优先');
  expect(
    send.mock.calls
      .filter(([path]) => path.startsWith('/api/v1/security/'))
      .map(([path, init]) => [path, init?.method ?? 'GET']),
  ).toEqual([['/api/v1/security/sandbox', 'GET']]);
});
it('远程管理员可只读查看服务电脑的沙箱状态，隐藏端点、域名和旧局域网入口', async () => {
  const { send } = await fixture('public');
  await show('security');
  await vi.waitFor(() => expect(page().text()).toContain('检测沙箱组件'));
  expect(page().text()).not.toMatch(/允许的自定义服务地址|公网访问|局域网/);
  expect(send.mock.calls.map(([path, init]) => [path, init?.method ?? 'GET'])).toEqual([
    ['/api/v1/admin/policy', 'GET'],
    ['/api/v1/security/sandbox', 'GET'],
  ]);
  await click('安全日志');
  await vi.waitFor(() => expect(page().text()).toContain('操作账号'));
  expect(page().text()).not.toContain(email);
});
it('手机互锁跳转聚焦对应开关，取消不操作，开放及关闭均按服务器回读', async () => {
  vi.stubGlobal('innerWidth', 390);
  const { admin } = await fixture();
  await admin.admin.updatePolicy(1, { sandbox_mode: 'off' });
  await show('users');
  await vi.waitFor(() => expect(page().text()).toContain('开启沙箱'));
  expect(page().get('[aria-label="开放普通用户注册、登录"]').attributes('disabled')).toBeDefined();
  await click('前往安全设置');
  await vi.waitFor(() => expect(document.activeElement?.getAttribute('aria-label')).toBe('沙箱'));
  await toggle('沙箱');
  expect(document.activeElement?.textContent?.trim()).toBe('取消');
  await click('取消', dialog());
  expect((await admin.admin.policy()).sandbox_mode).toBe('off');
  await toggle('沙箱');
  await confirm('开启沙箱');
  await page().get('[aria-label="打开设置分类"]').trigger('click');
  await click('用户管理');
  await toggle('开放普通用户注册、登录');
  expect(dialog().text()).toContain('首次开放');
  await confirm('开放普通用户访问');
  await page().get('[aria-label="打开设置分类"]').trigger('click');
  await click('安全');
  expect(page().get('[aria-label="沙箱"]').attributes('disabled')).toBeDefined();
  await click('前往用户管理');
  await vi.waitFor(() =>
    expect(document.activeElement?.getAttribute('aria-label')).toBe('开放普通用户注册、登录'),
  );
  await toggle('开放普通用户注册、登录');
  expect(dialog().text()).toContain('也会失效');
  await confirm('关闭普通用户访问');
  expect(page().text()).not.toContain('生成邀请码');
  expect((await admin.admin.policy()).user_access_enabled).toBe(false);
});
it('码值只在当次弹层展示，重发和撤销使用绑定用户，删除可撤回为禁用', async () => {
  const { addUser } = await fixture();
  await addUser();
  const clipboard = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: clipboard },
  });
  await show('users');
  await vi.waitFor(() => expect(page().text()).toContain(member));
  expect(
    page()
      .findAll('button')
      .filter((b) => b.text() === '删除用户'),
  ).toHaveLength(1);
  for (const title of ['生成邀请码', '生成密码重置码', '重新生成密码重置码']) {
    await click(title);
    if (title !== '生成邀请码') {
      expect(dialog().text()).toContain(member);
      expect(dialog().text()).toContain('确认对方身份后再私下发给本人');
    }
    await confirm(title);
    const code = dialog().get('code').text();
    expect(code.length).toBeGreaterThan(20);
    await click('复制', dialog());
    expect(clipboard).toHaveBeenLastCalledWith(code);
    await click('关闭', dialog());
    expect(body().text()).not.toContain(code);
    expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage)).not.toContain(code);
  }
  for (const title of [
    '作废邀请码',
    '作废密码重置码',
    '禁用用户',
    '启用用户',
    '删除用户',
    '撤销删除',
  ]) {
    await click(title);
    if (title === '删除用户') {
      expect(dialog().text()).toContain('7 天');
      expect(dialog().text()).toContain(member);
    }
    await confirm(title);
    if (title === '删除用户') expect(page().text()).toContain('前可撤销，过期后永久删除');
  }
  expect(page().text()).toContain('已禁用');
  expect(page().text()).not.toContain('撤销删除');
});
it('管理员超过五分钟只需确认，取消不提交，状态冲突后不代替用户重发', async () => {
  const { admin, auth, advance, send } = await fixture();
  if (auth.view?.state === 'authenticated')
    auth.view.session.reauth_until = new Date(0).toISOString();
  await show('users');
  await vi.waitFor(() => expect(page().get('[aria-label="开放普通用户注册、登录"]').attributes('aria-checked')).toBe('false'));
  advance();
  await toggle('开放普通用户注册、登录');
  expect(dialog().attributes('aria-label')).toBe('开放普通用户访问');
  await click('取消', dialog());
  await toggle('开放普通用户注册、登录');
  expect(send.mock.calls.filter(([, opts]) => opts.method === 'PATCH')).toHaveLength(0);
  await admin.admin.updatePolicy(1, { sandbox_mode: 'off' });
  await confirm('开放普通用户访问');
  expect(page().text()).toContain('页面信息刚有更新');
  expect(page().text()).toContain('开启沙箱');
  expect(send.mock.calls.filter(([, opts]) => opts.method === 'PATCH')).toHaveLength(1);
  expect(send.mock.calls.some(([path]) => path.endsWith('/auth/reauth'))).toBe(false);
});
it('发码后丢失响应，刷新列表供作废，不再发码', async () => {
  const { admin, send, jar, auth } = await fixture();
  await admin.admin.updatePolicy(1, { user_access_enabled: true });
  await show('users');
  await vi.waitFor(() => expect(page().text()).toContain('生成邀请码'));
  await click('生成邀请码');
  send.mockImplementationOnce(async (path, options) => {
    await jar(path, options);
    throw Error();
  });
  await confirm('生成邀请码');
  expect(auth.masked).toBe(true);
  await auth.check();
  await flushPromises();
  expect(page().text()).toContain('暂不确定操作是否成功');
  expect(page().text()).toContain('作废邀请码');
  expect(send.mock.calls.filter(([, opts]) => opts.method === 'POST')).toHaveLength(1);
  expect(body().find('code').exists()).toBe(false);
});
it('本机管理员登记精确域名、开关公网、批准端点和撤销', async () => {
  const { admin } = await fixture();
  await show();
  await click('公网访问');
  await vi.waitFor(() => expect(page().find('#domain-draft').exists()).toBe(true));
  await page().get('#domain-draft').setValue('*.example.invalid');
  await page().get('form').trigger('submit');
  expect(page().text()).toContain('请填写完整域名');
  await page().get('#domain-draft').setValue('HTTPS://Site.example.invalid/');
  await page().get('form').trigger('submit');
  await confirm('添加域名');
  await toggle('开放公网访问');
  await confirm('开放公网访问');
  expect((await admin.admin.network()).public_access_enabled).toBe(true);
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  await click('复制工作区地址');
  expect(writeText).toHaveBeenCalledWith('https://site.example.invalid/app');
  await click('删除');
  expect(dialog().text()).toContain('公网访问也会自动关闭');
  await confirm('删除域名');
  expect((await admin.admin.network()).public_access_enabled).toBe(false);
  useSettingsStore().accountCapabilities = { harnesses: [mockHarness('opencode')] };
  await click('安全');
  await vi.waitFor(() => expect(page().find('#endpoint-url').exists()).toBe(true));
  await page().get('[aria-label="所属 Harness"]').setValue('opencode');
  await submitEndpoint('https://api.example.invalid/?secret=test');
  expect(page().text()).toContain('?/# 后的参数');
  await submitEndpoint('https://api.example.invalid/v1');
  await confirm('允许该服务地址');
  expect((await admin.admin.endpoints()).items).toHaveLength(1);
  await click('取消允许');
  await confirm('取消允许');
  expect((await admin.admin.endpoints()).items).toHaveLength(0);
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
it('普通用户改密必须输入原密码，服务端复核过期后退出全部设备仍需先验密', async () => {
  const { advance, auth } = await fixture('local', true);
  await show('account');
  await click('修改密码');
  await page().get('form').trigger('submit');
  expect(document.activeElement?.id).toBe('account-password-0');
  await click('取消');
  advance();
  await click('退出全部设备');
  await confirm('退出全部设备');
  expect(page().text()).toContain('密码验证已过期');
  await click('退出全部设备');
  expect(dialog().attributes('aria-label')).toBe('验证当前密码');
  await dialog().get('input').setValue(pwd);
  await dialog().get('form').trigger('submit');
  await vi.waitFor(() => expect(dialog().attributes('aria-label')).toBe('退出全部设备'));
  await confirm('退出全部设备');
  await vi.waitFor(() => expect(auth.view).toBeNull());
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
    await click('数据备份与恢复');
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
it('普通用户恢复本人备份需复核，取消后不发送覆盖请求', async () => {
  const { auth } = await fixture('local', true);
  const settings = useSettingsStore();
  settings.backups = [backup()];
  const restore = vi.spyOn(settings, 'restoreBackup').mockResolvedValue(undefined);
  if (auth.view?.state === 'authenticated')
    auth.view.session.reauth_until = new Date(0).toISOString();
  await show();
  await click('数据备份与恢复');
  await click('恢复此备份');
  expect(dialog().attributes('aria-label')).toBe('验证当前密码');
  await click('取消', dialog());
  expect(restore).not.toHaveBeenCalled();
  await click('恢复此备份');
  await dialog().get('input').setValue(pwd);
  await dialog().get('form').trigger('submit');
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

it('体验模式独立开启，勾选模型不改变普通访问，关闭重开保留链接', async () => {
  const { admin } = await fixture();
  await show();
  await click('用户管理');
  await vi.waitFor(() => expect(page().find('[aria-label="允许体验 Codex"]').exists()).toBe(true));
  await page().get<HTMLInputElement>('[aria-label="允许体验 Codex"]').setValue(true);
  await flushPromises();
  const row = page()
    .findAll('label')
    .find((l) => l.text().includes('GPT-6 Luna'))!;
  await row.get<HTMLInputElement>('input').setValue(true);
  await flushPromises();
  expect((await admin.admin.demo()).harnesses[0].available_count).toBe(1);
  await toggle('体验模式');
  await confirm('开启体验模式');
  const first = await admin.admin.demoLink();
  await row.get<HTMLInputElement>('input').setValue(false);
  await flushPromises();
  expect((await admin.admin.demo()).harnesses[0].available_count).toBe(0);
  expect((await admin.admin.policy()).user_access_enabled).toBe(false);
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
