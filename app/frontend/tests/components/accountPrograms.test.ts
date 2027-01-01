import { webcrypto } from 'node:crypto';
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { IdentityClient } from '@/api/auth';
import { mockAccount, mockHarness, mockHarnessIds } from '@/api/mock/accountHarness';
import { useSettingsStore } from '@/stores/settings';
import { MockIdentityServer } from '@/api/mock/identity';
import { useAuthStore } from '@/stores/auth';
import ProgramPanel from '@/components/settings/ProgramPanel.vue';
import AcceptanceSettings from '@/components/settings/AcceptanceSettings.vue';

const password = crypto.randomUUID();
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
async function fixture(
  entry: 'local' | 'public',
  panel: string,
  readiness = 'ready',
  intercept?: (path: string, method: string) => Response | undefined,
  acceptance = false,
) {
  const server = new MockIdentityServer();
  const admin = new IdentityClient(server.browser());
  await admin.check();
  await admin.setup({ password, password_confirm: password });
  await admin.check();
  await admin.login({ password, remember: true });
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
      path.includes('/admin/')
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
  await auth.client.login({ password, remember: true });
  useSettingsStore().accountCapabilities = { harnesses: [mockHarness(panel)] };
  const options = { attachTo: document.body, global: { plugins: [getActivePinia()!] } };
  if (acceptance)
    mount(AcceptanceSettings, {
      ...options,
      props: { tabs: [{ harnessId: panel, label: panel, icon: panel }] },
    });
  else mount(ProgramPanel, { ...options, props: { harnessId: panel } });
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
it('远端管理员能管理运行 Curio 的电脑的版本，复核后确认卸载仅提交对应操作 ID', async () => {
  const calls = await fixture('public', 'opencode');
  expect(doc().text()).toContain('2.0.1');
  expect(doc().text()).toContain('Curio 自动管理');
  expect(doc().text()).not.toMatch(/选择已有程序|下载线路/);
  expect(calls.map((c) => c.path)).toEqual([
    '/api/v1/connection/opencode/versions',
    '/api/v1/admin/harnesses/opencode/program',
    '/api/v1/connection/opencode/versions/check',
  ]);
  expect(doc().text()).not.toMatch(/检查更新|卸载程序/);
  await click('管理');
  await click('卸载程序');
  expect(doc().get('[role="dialog"]').text()).toContain(
    '你的连接、历史对话和自行安装的程序都会保留',
  );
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
  ['退回上一版', 'rollback', 'versions/rollback'],
])('远端管理员确认「%s」后才向运行 Curio 的电脑提交操作', async (label, field, operation) => {
  const calls = await fixture('public', 'opencode', 'ready', (url) => {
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
  if (field === 'install') expect(doc().text()).toContain('选择已有程序');
  if (field !== 'install') {
    expect(doc().text()).toContain('Curio 自动管理');
    await click('管理');
    expect(doc().text()).toContain('检查更新');
  } else {
    expect(doc().text()).not.toContain('检查更新');
  }
  const sent = () => calls.filter((c) => c.path.endsWith('/' + operation));
  await click(label);
  const dialog = doc().get('[role="dialog"]');
  expect(dialog.text()).toContain(
    field === 'install' ? '将在运行 Curio 的电脑上安装程序' : '此次操作会同时影响工作台和体验区',
  );
  expect(sent()).toHaveLength(0);
  await click(label, true);
  expect(sent()).toHaveLength(1);
  expect(sent()[0].body).toEqual(field === 'install' ? {} : { action_id });
});
it('已有程序显示管理方式，取消使用只清空原路径', async () => {
  const calls = await fixture('local', 'opencode', 'ready', (url) => {
    if (url.includes('/admin/'))
      return Response.json({ ...host, desktop: true, path: '/opt/example/opencode-cli' });
    if (url.includes('/versions'))
      return Response.json({
        ...listing,
        current: { opencode: { version: '2.0.1', managed: false } },
        components: [{ id: 'opencode', label: 'OpenCode', version: '2.0.1', source: 'host' }],
        uninstall: null,
      });
  });
  expect(doc().text()).toContain('桌面端内置');
  expect(doc().text()).toContain('电脑上已安装');
  expect(doc().text()).not.toContain('卸载程序');
  await click('管理');
  await click('取消使用');
  expect(doc().get('[role="dialog"]').text()).toMatch(/不会删除.*原文件/);
  await click('取消使用', true);
  expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ path: '' });
  expect(calls.some((c) => c.path.endsWith('/uninstall'))).toBe(false);
});
it('本机管理员确认选择已有程序，提交值在确认时冻结', async () => {
  const calls = await fixture('local', 'antigravity');
  const path = '/opt/example/bin/agy';
  await click('选择已有程序');
  await doc().get('input').setValue(path);
  await click('确认路径');
  await doc().get('input').setValue('/opt/other');
  await click('选择已有程序', true);
  expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ path });
  expect(calls.some((c) => c.path.endsWith('/program/check'))).toBe(false);
});
it('测试执行方没有管理入口，禁止额外请求', async () => {
  expect(await fixture('local', 'fake')).toEqual([]);
});
it('两个旧路径同时失效时能一起取消使用', async () => {
  const calls = await fixture('local', 'codex', 'not_selected');
  await click('选择已有程序');
  await click('全部取消使用');
  await click('全部取消使用', true);
  expect(calls.find((item) => item.method === 'PATCH')?.body).toEqual({
    codex_path: '',
    acp_adapter_path: '',
  });
});
it('远程缺少可信的运行时须提示本机准备且不探测主机', async () => {
  const calls = await fixture('public', 'codex', 'not_selected');
  expect(doc().text()).not.toContain('Node');
  expect(calls.some((item) => item.path.endsWith('/program/check'))).toBe(false);
});
it.each([
  ['ready', 'Curio 自动管理'],
  ['unqualified', '兼容'],
  ['not_selected', '请选择或安装程序'],
  ['unavailable', '暂时无法运行此程序'],
])('程序面板显示资格与运行状态 %s，不隐式更改设置', async (status, message) => {
  const calls = await fixture('local', 'opencode', status);
  expect(doc().text()).toContain(message);
  expect(calls.every(({ method }) => method === 'GET' || method === 'POST')).toBe(true);
  expect(calls.filter(({ method }) => method === 'POST').every(({ path }) => path.endsWith('/versions/check'))).toBe(true);
});

it('程序选择结果不明时只读跟进维护状态，恢复后对照主机快照，不重复提交', async () => {
  let stage = 'initial';
  const path = '/opt/sample/bin/agy';
  const calls = await fixture('local', 'antigravity', 'not_selected', (url, method) => {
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
  await click('选择已有程序');
  await doc().get('input').setValue(path);
  await click('确认路径');
  await click('选择已有程序', true);
  expect(doc().text()).toContain('暂不确定操作是否成功');
  expect(useAuthStore().masked).toBe(true);
  await useAuthStore().check();
  await flushPromises();
  expect(doc().text()).toContain('不用重复点击');
  expect(doc().get('input').attributes('disabled')).toBeDefined();
  await vi.advanceTimersByTimeAsync(1600);
  await flushPromises();
  expect(doc().text()).toContain('正在刷新最新进度');
  stage = 'ready';
  await vi.advanceTimersByTimeAsync(1600);
  await flushPromises();
  expect(doc().text()).toContain('1.6.0');
  expect(doc().text()).toContain('请查看下方的最新程序状态');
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
  'HP-09 %s 无审核包说明原因，仍可检测并选择已有程序',
  async (id) => {
    const calls = await fixture('local', id, 'not_selected', (url) => {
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
    expect(doc().text()).toContain('当前系统暂无现成的安装包');
    expect(doc().text()).toContain('组件甲');
    expect(doc().text()).toContain('未安装');
    expect(doc().text()).not.toContain('检查更新');
    await click('选择已有程序');
    expect(doc().text()).toContain('扫描电脑上的程序');
    expect(doc().findAll('button').some((button) => button.text() === '一键安装')).toBe(false);
    expect(calls.every((c) => c.headers.get('X-Harness-Contract') === '2')).toBe(true);
  },
);

it.each([...mockHarnessIds, 'test-extra'])(
  'HP-04a %s 首次安装和已有程序并列，打开路径不会安装或检测',
  async (id) => {
    const calls = await fixture('local', id, 'not_selected', (url) => {
      if (!url.includes('/versions')) return;
      return Response.json({
        ...listing,
        readiness: 'not_selected',
        current: {},
        components: [{ id, label: id, version: null, source: 'missing' }],
        install: target,
        uninstall: null,
      });
    });
    expect(doc().text()).not.toMatch(/检查更新|更新版本|退回上一版|卸载程序/);
    const row = doc().get('[aria-label="选择程序"]');
    expect(row.findAll('button').map((el) => el.text())).toEqual(['一键安装', '选择已有程序']);
    expect(doc().find('input').exists()).toBe(false);
    const before = calls.length;
    await click('选择已有程序');
    expect(doc().text()).toContain('扫描电脑上的程序');
    await doc().get('input').setValue('/opt/custom');
    await click('选择已有程序');
    expect(doc().find('input').exists()).toBe(false);
    await click('选择已有程序');
    expect(doc().get('input').element.value).toBe('/opt/custom');
    expect(calls).toHaveLength(before);
  },
);

it.each(['missing', 'managed'])(
  'HP-04a 运行时就绪但 CLI 为 %s，缺少 ACP 时只提示补齐',
  async (source) => {
    await fixture('local', 'codex', 'not_selected', (url) => {
      if (!url.includes('/versions')) return;
      return Response.json({
        ...listing,
        readiness: 'not_selected',
        current: source === 'missing' ? {} : { cli: { version: '1.0', managed: true } },
        components: [
          { id: 'cli', label: 'Codex', source },
          { id: 'adapter', label: 'ACP', source: 'missing' },
          { id: 'node', label: 'Node.js', source: 'managed' },
        ],
        install: {
          ...target,
          versions: source === 'missing' ? { cli: '1.0', adapter: '1.0' } : { adapter: '1.0' },
        },
        uninstall: null,
        update: target,
        rollback: target,
      });
    });
    expect(doc().text()).not.toMatch(/检查更新|更新版本|退回上一版/);
    expect(doc().text()).toContain('一键安装');
    expect(doc().text()).not.toMatch(/ACP|Node/);
    await click('高级管理');
    expect(doc().text()).toContain('ACP');
  },
);

it('HP-04a 远程的已有程序不需要主机版本号即可收起，仍可手动查版本', async () => {
  const calls = await fixture('public', 'dsh', 'ready', (url) => {
    if (!url.includes('/versions')) return;
    return Response.json({
      ...listing,
      readiness: 'ready',
      current: {},
      uninstall: null,
      components: [{ id: 'dsh', label: 'DeepSeek Harness', version: null, source: 'host' }],
      install_reason: 'unavailable',
    });
  });
  expect(doc().text()).toContain('电脑上已安装');
  expect(doc().text()).not.toMatch(/暂时无法安装|检查更新|选择已有程序|下载线路/);
  await click('管理');
  expect(doc().text()).toContain('下载线路');
  expect(doc().text()).toContain('扫描电脑上的程序');
  await click('检查更新');
  await click('检查更新', true);
  expect(calls.filter((c) => c.path.endsWith('/versions/check')).map((c) => c.body)).toEqual([
    { trigger: 'open' },
    { trigger: 'manual' },
  ]);
});

it('HP-04a 安装中保留进度，完成后自动收起维护并允许启用，不会重新发起安装', async () => {
  let stage = 'idle';
  const calls = await fixture('local', 'opencode', 'not_selected', (url) => {
    if (url.endsWith('/install')) stage = 'downloading';
    if (!url.includes('/versions')) return;
    const complete = stage === 'completed';
    return Response.json({
      ...listing,
      readiness: complete ? 'ready' : stage === 'idle' ? 'not_selected' : 'busy',
      current: complete ? listing.current : {},
      busy: stage === 'downloading',
      install: stage === 'idle' ? target : null,
      uninstall: complete ? target : null,
      installation: {
        stage,
        operation: 'install',
        target: 'opencode',
        task_id: 'job',
        total: 200,
        downloaded: 100,
        cancellable: true,
      },
    });
  });
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  await click('一键安装');
  await click('一键安装', true);
  expect(doc().get('[role="progressbar"]').attributes('aria-valuenow')).toBe('50');
  expect(doc().text()).toContain('取消下载');
  expect(doc().text()).not.toContain('检查更新');
  stage = 'completed';
  await vi.advanceTimersByTimeAsync(1600);
  await flushPromises();
  expect(doc().text()).toContain('安装完成');
  expect(doc().text()).not.toMatch(/检查更新|一键安装|选择已有程序|卸载程序/);
  await click('管理');
  expect(doc().text()).toContain('检查更新');
  expect(calls.filter((c) => c.path.endsWith('/install'))).toHaveLength(1);
});

it('HP-04a 管理已有程序时，收起再打开保留未提交路径，检测无候选给出下一步', async () => {
  const calls = await fixture('local', 'opencode', 'ready', (url) => {
    if (url.includes('/versions'))
      return Response.json({
        ...listing,
        readiness: 'ready',
        current: { opencode: { version: '2.0.1', managed: false } },
        uninstall: null,
      });
    if (url.includes('/program')) return Response.json({ ...host, path: '/opt/old' });
  });
  await click('管理');
  await doc().get('input').setValue('/opt/new');
  await click('收起');
  expect(doc().find('input').exists()).toBe(false);
  await click('管理');
  expect(doc().get('input').element.value).toBe('/opt/new');
  expect(calls.some((c) => c.path.endsWith('/program/check'))).toBe(false);
  await click('扫描电脑上的程序');
  await click('扫描电脑上的程序', true);
  expect(doc().text()).toContain('没有自动找到可用程序');
  expect(calls.some((c) => c.method === 'PATCH')).toBe(false);
});

it('首次安装失败时保留原因，不提示操作缺失的更新按钮', async () => {
  await fixture('local', 'antigravity', 'not_selected', (url) => {
    if (!url.includes('/versions')) return;
    return Response.json({
      ...listing,
      current: {},
      readiness: 'not_selected',
      install: target,
      uninstall: null,
      installation: {
        stage: 'failed',
        operation: 'install',
        error: 'INSTALL_MISSING',
        target: 'antigravity',
      },
    });
  });
  expect(doc().text()).toContain('安装包已下架');
  expect(doc().text()).toContain('一键安装');
  expect(doc().text()).not.toContain('检查更新');
});

it('AC-46 自动接入失败后只需点一次推荐安装，使用后端核对的操作 ID', async () => {
  const calls = await fixture('local', 'opencode', 'not_selected', (url) => {
    if (url.includes('/versions'))
      return Response.json({
        ...listing,
        automatic: 'incompatible',
        readiness: 'not_selected',
        repair: target,
      });
  });
  await click('下载安装推荐版本');
  expect(doc().find('[role="dialog"]').exists()).toBe(false);
  expect(calls.filter((c) => c.path.endsWith('/versions/update')).map((c) => c.body)).toEqual([
    { action_id },
  ]);
});

it('程序失效时可直接换用推荐版，不会先卸载或发送本机路径', async () => {
  const calls = await fixture('local', 'opencode', 'not_selected', (url) => {
    if (url.includes('/versions'))
      return Response.json({
        ...listing,
        current: { opencode: { version: '2.2.7', managed: false } },
        readiness: 'not_selected',
        repair: target,
      });
    if (url.endsWith('/program'))
      return Response.json({ ...host, path: '/opt/opencode', error: 'PROGRAM_CHANGED' });
  });
  await click('换用推荐版');
  expect(doc().get('[role="dialog"]').text()).toContain('2.0.1');
  await click('换用推荐版', true);
  expect(
    calls
      .filter((c) => c.method === 'POST' && !c.path.endsWith('/check'))
      .map((c) => [c.path, c.body]),
  ).toEqual([['/api/v1/connection/opencode/versions/update', { action_id }]]);
});

it('旧版未启用的本机程序可直接重新检测，不查询验收任务或读取本机账号', async () => {
  const path = '/opt/bin/agy';
  const calls = await fixture('public', 'antigravity', 'unqualified', (url) => {
    if (url.includes('/versions'))
      return Response.json({
        ...listing,
        current: { antigravity: { version: '1.6.1', managed: false } },
        readiness: 'unqualified',
        qualification: { reason: 'unqualified', sources: [], job_id: 'old-job' },
      });
    if (url.endsWith('/program')) return Response.json({ ...host, path });
  });
  expect(doc().text()).not.toMatch(/验收|签发|实例编号/);
  await click('重新检测并使用');
  expect(doc().get('[role="dialog"]').text()).toContain(path);
  await click('重新检测并使用', true);
  expect(calls.filter((c) => c.method === 'PATCH').map((c) => c.body)).toEqual([{ path }]);
  expect(calls.some((c) => /harness-qualifications|\/native/.test(c.path))).toBe(false);
});

it('已发布的报告长期有效，管理员确认不兼容时可停用该组合', async () => {
  const combo = {
    harness_id: 'opencode',
    cli_version: '2.5.2',
    machine: 'linux',
    arch: 'x86_64',
    components: [],
  };
  const calls = await fixture(
    'local',
    'opencode',
    'ready',
    (url) => {
      if (url.includes('/versions'))
        return Response.json({
          ...listing,
          readiness: 'ready',
          qualification: {
            current_version: '2.5.2',
            repository_sync: true,
            sources: ['instance'],
            reason: 'qualified',
            execution_id: action_id,
          },
        });
      if (url.endsWith('/jobs'))
        return Response.json(
          {
            id: 'job',
            revision: 1,
            state: 'finished',
            items: [
              {
                id: 'i',
                harness_id: 'opencode',
                stage: 'passed',
                report_id: 'report',
                progress: { completed: 6, total: 6 },
              },
            ],
          },
          { status: 202 },
        );
      if (url.endsWith('/reports/report'))
        return Response.json({
          id: 'report',
          execution_id: action_id,
          repository_status: 'published',
          combo,
          actions: ['submit'],
          reason: null,
          checks: [],
        });
      if (url.endsWith('/catalogs')) return Response.json({ project_available: false });
      if (url.endsWith('/previews'))
        return Response.json(
          {
            action: 'disable',
            changes: [{ combo, sources: ['instance'] }],
            impact: { busy_harnesses: 0, tasks: 0 },
          },
          { status: 201 },
        );
    },
    true,
  );
  await click('重新验收当前版本');
  expect(doc().text()).toContain('已在本实例生效');
  expect(doc().text()).toContain('已推送版本清单');
  expect(doc().text()).not.toMatch(/续期|有效至|到期|Invalid Date/);
  await click('停用此组合');
  expect(calls.find((c) => c.path.endsWith('/previews'))?.body).toMatchObject({
    action: 'disable',
    reason: 'incompatible',
    items: [{ execution_id: action_id }],
  });
  expect(doc().get('dialog').text()).toContain('不兼容');
  expect(calls.some((c) => c.path.endsWith('/publications'))).toBe(false);
});

it('公网管理员点击验收才创建任务，缺环境时不自动批准或送审', async () => {
  let installed = false;
  const calls = await fixture(
    'public',
    'opencode',
    'unqualified',
    (url) => {
      if (url.includes('/versions'))
        return Response.json({
          ...listing,
          readiness: 'unqualified',
          qualification: {
            current_version: '2.5.2',
            min_version: '2.5.1',
            max_version: '2.6.3',
            sources: [],
            reason: 'unqualified',
            job_id: null,
            execution_id: action_id,
          },
        });
      if (url.endsWith('/compare')) return Response.json(false);
      if (url.endsWith('/jobs'))
        return Response.json(
          {
            id: 'job',
            revision: 2,
            state: 'finished',
            items: [
              {
                id: 'i',
                harness_id: 'opencode',
                stage: 'blocked',
                reason: 'environment_missing',
                progress: { completed: 0, total: 6 },
              },
            ],
          },
          { status: 202 },
        );
      if (url.endsWith('/environment'))
        return Response.json({
          state: installed ? 'ready' : 'missing',
          missing: installed ? [] : ['runner', 'signer'],
          machine: 'linux',
          arch: 'x86_64',
        });
    },
    true,
  );
  expect(calls.some((c) => c.path.endsWith('/jobs'))).toBe(false);
  await click('检测并验收新版');
  const writes = calls.filter(
    (c) => c.method === 'POST' && c.path.includes('harness-qualifications'),
  );
  expect(writes).toHaveLength(1);
  expect(writes[0].body).toMatchObject({ targets: [{ harness_id: 'opencode' }], force: false });
  expect(doc().text()).not.toMatch(/setup\.sh|运行器|实例编号|签发服务/);
  installed = true;
  await click('重新检测环境');
  expect(doc().text()).toContain('验收环境已就绪');
  expect(doc().text()).not.toContain('setup.sh');
  expect(calls.some((c) => c.path.endsWith('/environment/actions'))).toBe(false);
  await click('重新验收当前版本');
  expect(calls.filter((c) => c.path.endsWith('/jobs')).at(-1)?.body).toMatchObject({ force: true });
  const field = doc().get('input[aria-label="指定版本号"]');
  await field.setValue(' 2.5.3 ');
  await field.element
    .closest('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  await flushPromises();
  expect(calls.filter((c) => c.path.endsWith('/jobs')).at(-1)?.body).toMatchObject({
    targets: [{ harness_id: 'opencode', version: '2.5.3' }],
  });
  useSettingsStore().accountSettings = {
    ...mockAccount([mockHarness('opencode')]).settings,
    configuration_model: { harness_id: 'opencode', model: 'm', effort: 'low' },
  };
  await field.setValue('release-spring');
  await click('判断版本区间');
  expect(calls.at(-1)?.body).toEqual({
    harness_id: 'opencode',
    version: 'release-spring',
    settings_revision: 1,
  });
  expect(doc().text()).toContain('未确认在区间内');
  await field.setValue('2.5.2');
  expect(doc().text()).not.toContain('未确认在区间内');
});

it('缺少目标版本时可手动更新再检测，仅明确同意后请求下载', async () => {
  let revision = 0;
  const calls = await fixture(
    'public',
    'opencode',
    'ready',
    (path) => {
      if (path.includes('/versions'))
        return Response.json({ ...listing, qualification: { reason: 'ready', sources: [] } });
      if (path.endsWith('/choose') && revision === 2) {
        revision++;
        return Response.json({ code: 'REVISION_CONFLICT' }, { status: 409 });
      }
      const refresh = path.endsWith('/jobs/job');
      if (refresh || path.endsWith('/jobs') || path.endsWith('/choose')) {
        revision++;
        return Response.json(
          {
            id: 'job',
            revision,
            state: 'running',
            items: [
              {
                id: 'i',
                harness_id: 'opencode',
                stage: 'needs_choice',
                reason: 'missing_target',
                progress: { completed: 0, total: 6 },
                candidate_id: refresh ? '2' : String(revision),
                candidates: [{ download: true, cli_version: '2.99.1', components: [] }],
              },
            ],
          },
          { status: refresh ? 200 : 202 },
        );
      }
    },
    true,
  );
  await click('检测并验收新版');
  expect(doc().text()).toContain('2.99.1');
  const choices = () => calls.filter((c) => c.path.endsWith('/choose')).map((c) => c.body);
  expect(choices()).toHaveLength(0);
  await click('我已手动更新，重新检测');
  expect(choices()).toMatchObject([{ action: 'recheck', candidate_id: '1' }]);
  await click('下载并验收');
  expect(choices()).toHaveLength(3);
  expect(choices().at(-1)).toMatchObject({ action: 'download', candidate_id: '2', item_id: 'i' });
});

it('按适配器声明生成组件控件，单独查新版，联合验收只提示下载缺少的组件', async () => {
  const components = [
    {
      id: 'cli',
      label: 'Codex CLI',
      current_version: '0.179.0',
      min_version: '0.178.0',
      max_version: '0.179.0',
    },
    {
      id: 'adapter',
      label: 'Codex ACP',
      current_version: '2.14.1',
      min_version: '2.11.0',
      max_version: '2.14.1',
    },
    {
      id: 'bridge',
      label: '测试依赖',
      current_version: '1.0.0',
      min_version: '1.0.0',
      max_version: '1.0.0',
    },
  ];
  const calls = await fixture(
    'public',
    'codex',
    'ready',
    (path) => {
      if (path.endsWith('/versions'))
        return Response.json({
          ...listing,
          qualification: {
            reason: 'qualified',
            sources: [],
            components,
            current_version: '0.179.0',
          },
        });
      if (path.endsWith('/components/check'))
        return Response.json({
          local_version: '2.14.1',
          latest_version: '2.17.0',
          update_available: true,
          errors: [],
        });
      if (path.endsWith('/jobs'))
        return Response.json(
          {
            id: 'joint',
            revision: 1,
            state: 'running',
            items: [
              {
                id: 'c',
                harness_id: 'codex',
                stage: 'needs_choice',
                reason: 'missing_target',
                progress: { completed: 0, total: 6 },
                candidate_id: action_id,
                candidates: [
                  {
                    download: true,
                    cli_version: '0.179.0',
                    components: components.map((c) => ({
                      name: c.id,
                      label: c.label,
                      version: c.id === 'adapter' ? '2.17.0' : c.current_version,
                      download: c.id === 'adapter',
                    })),
                  },
                ],
              },
            ],
          },
          { status: 202 },
        );
    },
    true,
  );
  const group = (name: string) => doc().get('[role="group"][aria-label="' + name + '"]');
  expect(group('Codex CLI').text()).toContain('0.178.0 至 0.179.0');
  expect(group('Codex ACP').text()).toContain('2.11.0 至 2.14.1');
  expect(group('测试依赖').text()).toContain('1.0.0');
  await group('Codex ACP').get('button').trigger('click');
  await flushPromises();
  expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
    { harness_id: 'codex', component_id: 'adapter' },
  ]);
  expect(group('Codex CLI').text()).not.toContain('2.17.0');
  await click('选择最新版');
  await click('联合验收');
  expect(calls.at(-1)?.body).toMatchObject({
    targets: [
      { harness_id: 'codex', versions: { cli: '0.179.0', adapter: '2.17.0', bridge: '1.0.0' } },
    ],
  });
  expect(doc().text()).toContain('复用本机 · Codex CLI 0.179.0');
  expect(doc().text()).toContain('需下载 · Codex ACP 2.17.0');
  expect(calls.some((c) => c.path.endsWith('/choose'))).toBe(false);
});

it.each(['antigravity', 'opencode', 'codex', 'dsh'])(
  '%s 未安装时可单独安装官方最新版，无需手动管理依赖',
  async (id) => {
    const calls = await fixture('local', id, 'not_selected', (url) =>
      Response.json(url.includes('/admin/')
        ? { ...host, desktop_only: id === 'antigravity' }
        : { ...listing, readiness: 'not_selected', current: {}, uninstall: null,
            latest_install: true, install_reason: 'no_approved_package' }),
    );
    expect(doc().text().includes('不支持桌面端')).toBe(id === 'antigravity');
    expect(doc().text()).not.toMatch(/暂无现成|ACP|Node/);
    await click('一键安装最新版');
    await click('一键安装最新版', true);
    const installs = calls.filter((call) => call.path.endsWith('/install'));
    expect(installs).toHaveLength(1);
    expect(installs[0].path).toBe('/api/v1/connection/' + id + '/install');
    expect(installs[0].body).toEqual({ channel: 'latest' });
  },
);

it('选定 agy 后隐藏桌面端提示和安装入口', async () => {
  let installed = false;
  await fixture('local', 'antigravity', 'not_selected', (url) => {
    if (url.endsWith('/install')) installed = true;
    if (url.includes('/admin/')) return Response.json({ ...host, desktop_only: !installed });
    return Response.json({
      ...listing,
      current: installed ? { antigravity: { version: '1.6.7', managed: true } } : {},
      latest_install: !installed,
      readiness: installed ? 'ready' : 'not_selected',
    });
  });
  expect(doc().text()).toContain('不支持桌面端');
  await click('一键安装最新版');
  await click('一键安装最新版', true);
  expect(doc().text()).toContain('1.6.7');
  expect(doc().text()).not.toMatch(/不支持桌面端|一键安装最新版/);
});
