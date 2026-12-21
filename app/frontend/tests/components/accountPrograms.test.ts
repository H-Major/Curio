import { webcrypto } from 'node:crypto';
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { h } from 'vue';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { IdentityClient } from '@/api/auth';
import { mockHarness, mockHarnessIds } from '@/api/mock/accountHarness';
import { useSettingsStore } from '@/stores/settings';
import { MockIdentityServer } from '@/api/mock/identity';
import { useAuthStore } from '@/stores/auth';
import ReauthBoundary from '@/components/auth/ReauthBoundary.vue';
import ProgramPanel from '@/components/settings/ProgramPanel.vue';
import SandboxPanel from '@/components/settings/SandboxPanel.vue';

const password = crypto.randomUUID();
const email = 'admin@example.invalid';
const action_id = 'a'.repeat(64);
const target = { versions: { opencode: '2.0.1' }, action_id, reversible: false, download_size: 0 };
const listing = {
  current: { opencode: { version: '2.0.1', managed: true, revoked: null } },
  recommended: { opencode: '2.0.1' },
  previous: {},
  download_size: 0,
  installation: { stage: 'idle', target: 'opencode', task_id: null },
  uninstall: target,
  busy: false,
};
const host = {
  path: '',
  adapter_path: '',
  suggestions: [],
  platform: 'linux',
  download_source: 'auto',
  candidates: [],
};
const sandbox = {
  revision: 3,
  status: 'missing',
  platform: 'linux',
  component: { name: 'Bubblewrap', installable: true },
  installation: { stage: 'idle' },
  download_source: 'official',
};
async function fixture(
  entry: 'local' | 'public',
  panel: string,
  readiness = 'ready',
  onReady?: (value: boolean) => void,
  intercept?: (path: string, method: string) => Response | undefined,
) {
  const server = new MockIdentityServer();
  const admin = new IdentityClient(server.browser());
  await admin.check();
  await admin.setup({ email, password, password_confirm: password, setup_code: server.setupCode });
  await admin.check();
  await admin.login({ email, password, remember: true });
  if (entry === 'public') {
    await admin.admin.domains({ previous: [], domains: ['site.example.invalid'] });
    await admin.admin.setNetwork(1, true);
  }
  const jar = server.browser(entry);
  const calls: { path: string; method: string; body?: object; headers: Headers }[] = [];
  vi.stubGlobal('fetch', async (path: string, opts: RequestInit) => {
    if (path.includes('/auth/')) return jar(path, opts);
    calls.push({
      path,
      method: opts.method!,
      body: opts.body ? JSON.parse(String(opts.body)) : undefined,
      headers: new Headers(opts.headers),
    });
    const overridden = intercept?.(path, opts.method!);
    if (overridden) return overridden;
    return Response.json(
      path.includes('/security/')
        ? sandbox
        : path.includes('/admin/')
          ? panel === 'codex'
            ? { ...host, path: '/opt/example/codex', adapter_path: '/opt/example/index.js' }
            : host
          : panel === 'codex'
            ? { ...listing, readiness, current: {}, runtime_required: entry === 'public' }
            : panel === 'antigravity'
              ? { ...listing, readiness, current: {}, install: target, uninstall: null }
              : { ...listing, readiness },
    );
  });
  const auth = useAuthStore();
  await auth.check();
  await auth.client.login({ email, password, remember: true });
  useSettingsStore().accountCapabilities = { harnesses: [mockHarness(panel)] };
  mount(ReauthBoundary, {
    attachTo: document.body,
    global: { plugins: [getActivePinia()!] },
    slots: {
      default: () =>
        panel === 'sandbox'
          ? h(SandboxPanel, { revision: 3 })
          : h(ProgramPanel, { harnessId: panel, onReady }),
    },
  });
  await flushPromises();
  return calls;
}
const doc = () => new DOMWrapper(document.body);
async function click(label: string, dialog = false) {
  const scope = dialog ? doc().get('[role="dialog"]') : doc();
  const button = scope.findAll('button').find((b) => b.text() === label);
  expect(button, label).toBeDefined();
  await button!.trigger('click');
  await flushPromises();
}
enableAutoUnmount(afterEach);
beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto);
  setActivePinia(createPinia());
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
it('远端管理员只读由 CurioTree 管理的版本，复核后确认卸载仅提交对应操作 ID', async () => {
  const calls = await fixture('public', 'opencode');
  expect(doc().text()).toContain('2.0.1');
  expect(doc().text()).toContain('由 CurioTree 管理');
  expect(doc().text()).not.toMatch(/使用已有程序|下载线路/);
  expect(calls.map((c) => c.path)).toEqual([
    '/api/v1/connection/opencode/versions',
    '/api/v1/connection/opencode/versions/check',
  ]);
  await click('卸载程序');
  expect(doc().get('[role="dialog"]').text()).toContain('保留个人连接、数据和自行安装的程序');
  expect(calls.some((c) => c.path.endsWith('/uninstall'))).toBe(false);
  expect(document.activeElement?.textContent?.trim()).toBe('取消');
  await click('卸载程序', true);
  const op = calls.find((c) => c.path.endsWith('/uninstall'));
  expect(op?.body).toEqual({ action_id });
  expect(op?.headers.has('X-CSRF-Token')).toBe(true);
});
it.each([
  ['一键安装', 'install', 'install'],
  ['更新版本', 'update', 'versions/update'],
  ['回退版本', 'rollback', 'versions/rollback'],
])('远端管理员确认「%s」后才向服务电脑提交操作', async (label, field, operation) => {
  const calls = await fixture('public', 'opencode', 'ready', undefined, (url) => {
    if (!url.includes('/versions')) return;
    return Response.json({
      ...listing,
      current: field === 'install' ? {} : listing.current,
      components: [
        {
          id: 'opencode',
          label: 'OpenCode',
          version: field === 'install' ? null : '2.0.1',
          source: field === 'install' ? 'missing' : 'managed',
        },
      ],
      [field]: { ...target, versions: { opencode: field === 'rollback' ? '2.0.0' : '2.0.2' } },
    });
  });
  expect(doc().text()).not.toContain('使用已有程序');
  if (field !== 'install') expect(doc().text()).toContain('由 CurioTree 管理');
  const sent = () => calls.filter((c) => c.path.endsWith('/' + operation));
  await click(label);
  const dialog = doc().get('[role="dialog"]');
  expect(dialog.text()).toContain(field === 'install' ? '在服务电脑上安装' : '影响所有用户');
  expect(sent()).toHaveLength(0);
  await click(label, true);
  expect(sent()).toHaveLength(1);
  expect(sent()[0].body).toEqual(field === 'install' ? {} : { action_id });
});
it('已有程序显示管理方式，解除关联只清空原路径', async () => {
  const calls = await fixture('local', 'opencode', 'ready', undefined, (url) => {
    if (url.includes('/admin/')) return Response.json({ ...host, path: '/opt/example/opencode' });
    if (url.includes('/versions'))
      return Response.json({
        ...listing,
        current: { opencode: { version: '2.0.1', managed: false } },
        components: [{ id: 'opencode', label: 'OpenCode', version: '2.0.1', source: 'host' }],
        uninstall: null,
      });
  });
  expect(doc().text()).toContain('由用户自行管理');
  expect(doc().text()).not.toContain('卸载程序');
  await click('解除关联');
  expect(doc().get('[role="dialog"]').text()).toContain('原文件会保留');
  await click('解除关联', true);
  expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ path: '' });
  expect(calls.some((c) => c.path.endsWith('/uninstall'))).toBe(false);
});
it('本机管理员确认使用已有程序，提交值在确认时冻结', async () => {
  const calls = await fixture('local', 'antigravity');
  const path = '/opt/example/bin/agy';
  await doc().get('input').setValue(path);
  await click('使用已有程序');
  await doc().get('input').setValue('/opt/other');
  await click('使用已有程序', true);
  expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ path });
  expect(calls.some((c) => c.path.endsWith('/program/check'))).toBe(false);
});
it('系统组件线路只提交线路与系统修订，无提权口令字段', async () => {
  const calls = await fixture('local', 'sandbox');
  expect(doc().find('input').exists()).toBe(false);
  await click('更改组件线路');
  await click('更改组件线路', true);
  const op = calls.find((c) => c.method === 'PATCH');
  expect(op?.body).toEqual({ download_source: 'domestic_first' });
  expect(op?.headers.get('If-Match')).toBe('"3"');
});
it('测试执行方没有管理入口，禁止额外请求', async () => {
  expect(await fixture('local', 'fake')).toEqual([]);
});
it('两个旧路径同时失效时能一起解除关联', async () => {
  const calls = await fixture('local', 'codex', 'not_selected');
  await click('同时解除两项关联');
  await click('同时解除两项关联', true);
  expect(calls.find((item) => item.method === 'PATCH')?.body).toEqual({
    codex_path: '',
    acp_adapter_path: '',
  });
});
it('远程缺少可信的运行时须提示本机准备且不探测主机', async () => {
  const calls = await fixture('public', 'codex', 'not_selected');
  expect(doc().text()).toContain('准备经审核的 Node 运行时');
  expect(calls.some((item) => item.path.includes('/program'))).toBe(false);
});
it.each([
  ['ready', '可以全局启用'],
  ['unqualified', '尚未通过隔离验收'],
  ['sandbox_off', '设置 → 安全'],
  ['not_selected', '请先选择或安装'],
  ['unavailable', '缺少可用的隔离环境'],
])('全局开关服从程序资格与沙箱状态 %s', async (status, message) => {
  const onReady = vi.fn();
  await fixture('local', 'opencode', status, onReady);
  expect(doc().text()).toContain(message);
  expect(onReady).toHaveBeenLastCalledWith(status === 'ready');
});

it('程序选择结果不明时只读跟进维护状态，恢复后对照主机快照，不重复提交', async () => {
  let stage = 'initial';
  const path = '/opt/sample/bin/agy';
  const calls = await fixture('local', 'antigravity', 'not_selected', undefined, (url, method) => {
    if (method === 'PATCH') {
      stage = 'busy';
      throw new TypeError('connection lost');
    }
    if (stage === 'initial') return;
    if (url.endsWith('/versions'))
      return Response.json({
        ...listing,
        readiness: stage === 'busy' ? 'busy' : 'ready',
        busy: stage === 'busy',
        current: stage === 'busy' ? {} : { antigravity: { version: '1.6.0', managed: false } },
      });
    if (url.endsWith('/program'))
      return Response.json({ ...host, path: stage === 'busy' ? '' : path });
  });
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  await doc().get('input').setValue(path);
  await click('使用已有程序');
  await click('使用已有程序', true);
  expect(doc().text()).toContain('提交结果不明');
  expect(useAuthStore().masked).toBe(true);
  await useAuthStore().check();
  await flushPromises();
  expect(doc().text()).toContain('请勿重复提交');
  expect(doc().get('input').attributes('disabled')).toBeDefined();
  await vi.advanceTimersByTimeAsync(1600);
  await flushPromises();
  expect(doc().text()).toContain('正在重新读取状态');
  stage = 'ready';
  await vi.advanceTimersByTimeAsync(1600);
  await flushPromises();
  expect(doc().text()).toContain('1.6.0');
  expect(doc().text()).toContain('请核对最新程序信息');
  expect(doc().get('input').element.value).toBe(path);
  const count = calls.length;
  await vi.advanceTimersByTimeAsync(3500);
  expect(calls).toHaveLength(count);
  expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(1);
  expect(
    calls.slice(calls.findIndex((c) => c.method === 'PATCH') + 1).every((c) => c.method === 'GET'),
  ).toBe(true);
});

it.each([...mockHarnessIds, 'test-extra'])(
  'HP-09 %s 无审核包说明原因，仍可检测并使用已有程序',
  async (id) => {
    const calls = await fixture('local', id, 'not_selected', undefined, (url) => {
      if (!url.includes('/versions')) return;
      return Response.json({
        ...listing,
        readiness: 'not_selected',
        current: {},
        recommended: {},
        install: target,
        uninstall: null,
        components: [{ id: 'custom-part', label: '组件甲', version: null, source: 'missing' }],
        install_reason: 'no_approved_package',
      });
    });
    expect(doc().text()).toContain('暂无已审核安装包');
    expect(doc().text()).toContain('组件甲');
    expect(doc().text()).toContain('未安装');
    expect(doc().text()).toContain('检测本机程序');
    expect(doc().text()).toContain('使用已有程序');
    expect(doc().text()).not.toContain('一键安装');
    expect(calls.every((c) => c.headers.get('X-Harness-Contract') === '2')).toBe(true);
  },
);
