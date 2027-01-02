import { voiceDeviceKey } from '@/remote/scope';
import { mobileViewport } from '../mobileViewport';
import { useAuthStore } from '@/stores/auth';
import { rejection } from '@/api/auth';
import { clearToasts, useToasts } from '@/lib/toast';
import { responseError } from '@/api/errors';
import { touch } from '../touch';
import { workspacePinia } from '../workspaceAccount';
import { nextTick } from 'vue';
import { getActivePinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { createMemoryHistory, createRouter } from 'vue-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import App from '@/Workspace.vue';
import MachineShell from '@/remote/MachineShell.vue';
import BranchWorkspaceView from '@/components/views/BranchWorkspaceView.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import ApprovalSettings from '@/components/settings/ApprovalSettings.vue';
import { useSettingsNavigation } from '@/composables/useSettingsNavigation';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore } from '@/stores';
import { mockHarness } from '@/api/mock/accountHarness';

const page = '[data-testid="settings-page"]';
const resizer = '[data-testid="sidebar-resizer"]';
const account = '[data-testid="sidebar-settings-section"]';
const entry = account + ' button';
const scroll = HTMLElement.prototype.scrollIntoView;
const body = () => new DOMWrapper(document.body);
const button = (label: string) =>
  body()
    .findAll(page + ' button')
    .find((el) => el.text() === label)!;
const escape = (isComposing = false) =>
  window.dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Escape', isComposing, cancelable: true }),
  );

function createTestRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        name: 'branch',
        path: '/trees/:treeId/branches/:branchId',
        component: BranchWorkspaceView,
        props: true,
      },
    ],
  });
}
const path = '/trees/tree-recursion/branches/b-root';
async function mountWorkspace() {
  const router = createTestRouter();
  await router.push(path);
  const app = mount(App, { attachTo: document.body, global: { plugins: [router] } });
  await vi.waitFor(() => expect(app.find('article').exists()).toBe(true));
  return { app, router };
}
async function openFromApp() {
  const { app, router } = await mountWorkspace();
  const article = app.get('article').element;
  app.get<HTMLButtonElement>(entry).element.focus();
  await app.get(entry).trigger('click');
  await flushPromises();
  return { app, router, article };
}

let mock: MockCurioServer;
enableAutoUnmount(afterEach);
beforeEach(async () => {
  vi.stubGlobal('innerWidth', 1280);
  HTMLElement.prototype.scrollIntoView = vi.fn();
  localStorage.clear();
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  await useSettingsStore().init();
  await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
});
afterEach(() => {
  delete document.documentElement.dataset.curioSidebarWidth;
  useRunStore().disposeWs();
  mock.clearAllTimers();
  setTransportForTest(null);
  vi.unstubAllGlobals();
  HTMLElement.prototype.scrollIntoView = scroll;
});

it('SET-03 设置模块尚未加载时先显示可返回的设置页', async () => {
  let finishLoad!: (module: { default: typeof SettingsModal }) => void;
  const loading = new Promise<{ default: typeof SettingsModal }>((resolve) => {
    finishLoad = resolve;
  });
  vi.doMock('@/components/modals/SettingsModal.vue', () => loading);
  try {
    const { app, router } = await mountWorkspace();
    const trigger = app.get<HTMLButtonElement>(entry);
    trigger.element.focus();
    await trigger.trigger('click');
    await vi.waitFor(() =>
      expect(body().get(`${page} [role="status"]`).text()).toBe('正在加载设置…'),
    );
    expect(app.get('.workspace-shell').attributes()).toHaveProperty('inert');

    await button('返回对话').trigger('click');
    await flushPromises();
    expect(body().find(page).exists()).toBe(false);
    expect(document.activeElement).toBe(trigger.element);

    finishLoad({ default: SettingsModal });
    await flushPromises();
    expect(body().find(page).exists()).toBe(false);

    await trigger.trigger('click');
    await flushPromises();
    expect(body().get(`${page} h2`).text()).toBe('外观与阅读');
    expect(body().find(`${page} [role="status"]`).exists()).toBe(false);
    router.back();
    await flushPromises();
    expect(body().find(page).exists()).toBe(false);
  } finally {
    vi.doUnmock('@/components/modals/SettingsModal.vue');
  }
});

it('SET-01、04 共享栏宽、隔离工作区，连续换页只后退一次并保留原对话', async () => {
  document.documentElement.dataset.curioSidebarWidth = '310';
  const { app, router, article } = await openFromApp();
  expect(app.get(account).text()).toBe('设置');
  expect(app.get(account).find('[aria-haspopup="menu"]').exists()).toBe(false);
  const settings = body().get(page);
  expect(settings.get('aside').attributes('style')).toContain('310px');
  expect(settings.find('[aria-label="关闭弹窗"]').exists()).toBe(false);
  expect(settings.get('h2').text()).toBe('外观与阅读');
  const grip = settings.get(resizer);
  for (const [key, expected] of [
    ['End', '420'],
    ['Home', '240'],
    ['ArrowRight', '250'],
  ]) {
    await grip.trigger('keydown', { key });
    expect(grip.attributes('aria-valuenow')).toBe(expected);
  }
  await grip.trigger('pointerdown', { button: 0 });
  window.dispatchEvent(new MouseEvent('pointermove', { clientX: 320 }));
  window.dispatchEvent(new Event('blur'));
  window.dispatchEvent(new MouseEvent('pointermove', { clientX: 412 }));
  expect(document.documentElement.dataset.curioSidebarWidth).toBe('320');
  await button('输入与语音').trigger('click');
  await button('模型与搜索').trigger('click');
  router.back();
  await flushPromises();
  expect(body().find(page).exists()).toBe(false);
  expect(app.get('article').element).toBe(article);
  expect(app.get('[data-testid="desktop-sidebar"]').attributes('style')).toContain('320px');
  expect(document.activeElement).toBe(app.get(entry).element);
  router.forward();
  await flushPromises();
  expect(
    body()
      .get(page + ' h2')
      .text(),
  ).toBe('模型与搜索');
  await button('返回对话').trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe(path);
  expect(body().find(page).exists()).toBe(false);
});

it('PA-01 可选择审批方式时，只有主动切回自动审批才确认', async () => {
  mount(ApprovalSettings, { attachTo: document.body, props: { demo: true } });
  const choice = (id: string) => body().get<HTMLInputElement>(`input[name="approval-mode"][value="${id}"]`);
  expect(choice('auto').element.checked).toBe(true);
  expect(body().findAll('[role="dialog"]')).toHaveLength(0);
  await choice('manual').trigger('click');
  await flushPromises();
  expect(mock.state.settings.approval_mode).toBe('manual');
  expect(choice('manual').element.checked).toBe(true);
  await choice('auto').trigger('click');
  await flushPromises();
  const cancel = body().findAll('[role="dialog"] button').find((el) => el.text() === '取消')!;
  await cancel.trigger('click');
  await flushPromises();
  expect(choice('manual').element.checked).toBe(true);
  await choice('auto').trigger('click');
  await flushPromises();
  const confirm = body().findAll('[role="dialog"] button').find((el) => el.text() === '开启自动审批')!;
  await confirm.trigger('click');
  await flushPromises();
  expect(mock.state.settings.approval_mode).toBe('auto');
});

it('PA-01 普通实例显示原生工具权限，恢复默认设置重置审批方式', async () => {
  await useSettingsStore().savePreferences({ approval_mode: 'manual' });
  await openFromApp();
  await button('模型与搜索').trigger('click');
  await vi.waitFor(() => expect(body().text()).toContain('原生工具权限'));
  expect(body().find('input[name="approval-mode"]').exists()).toBe(false);
  await button('恢复默认设置').trigger('click');
  await flushPromises();
  expect(mock.state.settings.approval_mode).toBe('auto');
});

it('SET-09 导航名称前显示品牌图标，动态项使用通用图标', async () => {
  useSettingsStore().accountCapabilities = {harnesses:['codex','opencode','antigravity','dsh','custom'].map(mockHarness)};
  const dialog = mount(SettingsModal, { global:{stubs:{AccountHarnessPanel:true}}, props: { open: true } });
  await flushPromises();
  const tabs = body().get('#harness-settings-tabs');
  expect(tabs.findAll('button').map((tab) => tab.text())).toEqual([
    'Codex', 'OpenCode', 'Antigravity', 'DeepSeek Harness', 'custom',
  ]);
  expect(dialog.findAllComponents(HarnessIcon).map((icon) => icon.props('harness'))).toEqual([
    'codex', 'opencode', 'antigravity', 'dsh','custom',
  ]);
  for (const tab of tabs.findAll('button').slice(0, 4)) {
    const icon = tab.get('.harness-icon:first-child');
    expect(icon.attributes('aria-hidden')).toBe('true');
    expect(icon.findAll('img').map((image) => image.attributes('alt'))).toEqual(['', '']);
  }
  expect(button('custom').get('svg:first-child').attributes('aria-hidden')).toBe('true');
  await button('Codex').get('.harness-icon').trigger('click');
  expect(button('Codex').attributes('aria-current')).toBe('page');
});

it('手机菜单单指轻触无需合成 click，滑动不打开侧栏', async () => {
  mobileViewport(402);
  const { app } = await mountWorkspace();
  const trigger = app.get('[data-sidebar-trigger]');
  const point = { identifier: 1, clientX: 26, clientY: 88 };
  const start = () => trigger.trigger('touchstart', { touches: [point] });
  const end = () => trigger.trigger('touchend', { touches: [], changedTouches: [point] });
  await start();
  await trigger.trigger('touchmove', { changedTouches: [{ ...point, clientX: 65 }] });
  await end();
  expect(body().find('[data-sidebar-drawer]').exists()).toBe(false);
  await start();
  await end();
  expect(body().find('[data-sidebar-drawer]').exists()).toBe(true);
});

it('SET-06 手机左侧栏底部直接打开设置菜单，返回后抽屉保持关闭', async () => {
  mobileViewport(390);
  const { app } = await mountWorkspace();
  const trigger = app.get('[data-sidebar-trigger]');
  await trigger.trigger('click');
  const footer = body().get(account);
  expect(footer.text()).toBe('设置');
  expect(footer.find('[aria-haspopup="menu"]').exists()).toBe(false);
  await footer.get('button').trigger('click');
  await flushPromises();
  expect(body().get(page).find('main').exists()).toBe(false);
  await button('返回对话').trigger('click');
  await flushPromises();
  expect(body().find(page).exists()).toBe(false);
  expect(body().find('[data-sidebar-drawer]').exists()).toBe(false);
  expect(document.activeElement).toBe(trigger.element);
});

it('SET-06 桌面远端工作区显示输入偏好并隐藏语音', async () => {
  const target = getActivePinia()!;
  const local = workspacePinia();
  setActivePinia(target);
  const auth = useAuthStore();
  auth.view = { ...auth.view!, entry: 'public' };
  const modal = mount(SettingsModal, {
    attachTo: document.body,
    props: { open: true },
    global: { plugins: [target], provide: { [voiceDeviceKey]: local } },
  });
  await button('输入').trigger('click');
  const detail = body().get(page).get('main');
  expect(detail.text()).toContain('发送快捷键');
  expect(detail.text()).not.toContain('语音');
  modal.unmount();
});

it('SET-06 手机公网访问可切换默认引导，隐藏发送快捷键与语音', async () => {
  mobileViewport(390);
  const auth = useAuthStore();
  auth.view = { ...auth.view!, entry: 'public' };
  const modal = mount(SettingsModal, { attachTo: document.body, props: { open: true } });
  await button('输入').trigger('click');
  const detail = body().get(page).get('main');
  expect(detail.text()).not.toMatch(/发送快捷键|语音/);
  const toggle = detail.get<HTMLInputElement>('input[type="checkbox"]');
  expect(toggle.element.checked).toBe(true);
  await toggle.setValue(false);
  expect(useSettingsStore().localPrefs.defaultSteer).toBe(false);
  setActivePinia(workspacePinia());
  expect(useSettingsStore().localPrefs.defaultSteer).toBe(false);
  useSettingsStore().resetLocalPreferences();
  expect(useSettingsStore().localPrefs.defaultSteer).toBe(true);
  modal.unmount();
});

it('SET-06 手机先显示菜单，点选进入详情，右滑或按返回回到原分类', async () => {
  mobileViewport(390);
  const modal = mount(SettingsModal, { attachTo: document.body, props: { open: true } });
  const settings = body().get(page);
  const nav = settings.get('aside');
  expect(settings.find('main').exists()).toBe(false);
  expect(nav.find('[aria-current]').exists()).toBe(false);
  await button('Harness 设置').trigger('click');
  expect(button('Harness 设置').attributes('aria-expanded')).toBe('false');
  expect(settings.find('main').exists()).toBe(false);

  await button('外观与阅读').trigger('click');
  const main = settings.get('main').element;
  const heading = settings.get('main h2').element;
  expect(document.activeElement).toBe(heading);
  main.scrollTop = 86;
  const swipe = (target: Element, x: number, y = 100) => {
    touch(target, 'touchstart', 90);
    touch(target, 'touchmove', x, y, 80, false);
    return touch(target, 'touchend', x, y, 100);
  };
  expect(swipe(main.querySelector('input[type="range"]')!, 275).defaultPrevented).toBe(false);
  expect(swipe(main, 100, 260).defaultPrevented).toBe(false);
  expect(swipe(main, 30).defaultPrevented).toBe(false);
  const overlay = document.body.appendChild(document.createElement('div'));
  overlay.setAttribute('role', 'dialog');
  expect(swipe(main, 275).defaultPrevented).toBe(false);
  overlay.remove();
  touch(main, 'touchstart', 90);
  touch(main, 'touchmove', 265);
  touch(main, 'touchcancel', 265);
  await nextTick();
  expect(nav.element.hasAttribute('inert')).toBe(true);

  expect(swipe(heading, 275).defaultPrevented).toBe(true);
  await nextTick();
  expect(nav.element.hasAttribute('inert')).toBe(false);
  expect(main.closest('[inert]')).not.toBeNull();
  expect(document.activeElement).toBe(button('外观与阅读').element);
  expect(button('Harness 设置').attributes('aria-expanded')).toBe('false');
  await button('外观与阅读').trigger('click');
  expect(settings.get('main').element.scrollTop).toBe(86);
  await button('返回设置菜单').trigger('click');
  await button('输入与语音').trigger('click');
  expect(settings.get('main h2').text()).toBe('输入与语音');
  expect(main.scrollTop).toBe(0);
  escape();
  await nextTick();
  expect(document.activeElement).toBe(button('输入与语音').element);
  expect(modal.emitted('update:open')).toBeUndefined();
  escape();
  expect(modal.emitted('update:open')).toEqual([[false]]);
  await modal.setProps({ open: false });
  await modal.setProps({ open: true });
  expect(body().find(page + ' main').exists()).toBe(false);
});

it('SET-06 手机菜单可从分类行右滑，短拖回弹，整页滑出后才关闭设置', async () => {
  mobileViewport(390);
  const modal = mount(SettingsModal, { attachTo: document.body, props: { open: true } });
  const settings = body().get<HTMLElement>(page).element;
  const row = button('输入与语音').element;
  touch(row, 'touchstart', 90);
  expect(touch(row, 'touchmove', 98, 240).defaultPrevented).toBe(false);
  touch(row, 'touchend', 98, 240);
  touch(row, 'touchstart', 90);
  touch(row, 'touchmove', 120, 100, 200);
  touch(row, 'touchend', 120, 100, 300);
  await flushPromises();
  expect(modal.emitted('update:open')).toBeUndefined();
  expect(settings.querySelector('main')).toBeNull();

  let finish!: () => void;
  const finished = new Promise<void>((resolve) => (finish = resolve));
  Object.defineProperty(settings, 'getAnimations', { value: () => [{ finished }] });
  touch(row, 'touchstart', 90);
  touch(row, 'touchmove', 285, 100, 80, false);
  await nextTick();
  expect(settings.style.transform).toBe('translateX(50%)');
  expect(touch(row, 'touchend', 285, 100, 100).defaultPrevented).toBe(true);
  await flushPromises();
  expect(modal.emitted('update:open')).toBeUndefined();
  finish();
  await flushPromises();
  expect(modal.emitted('update:open')).toEqual([[false]]);
});

it('SET-03、06 手机快捷入口仍直达，跨断点保留详情并取消未完成的右滑', async () => {
  mobileViewport(959);
  const modal = mount(SettingsModal, {
    global: { stubs: { AccountHarnessPanel: true } },
    attachTo: document.body,
    props: { open: true, connectionTarget: { harness: 'codex' } },
  });
  const settings = body().get(page);
  expect(settings.get('main h2').text()).toBe('Codex');
  await button('返回设置菜单').trigger('click');
  expect(document.activeElement).toBe(button('Codex').element);
  await button('输入与语音').trigger('click');
  const shortcuts = 'input[name="send-shortcut"]';
  expect(settings.findAll(shortcuts)).toHaveLength(0);
  const main = settings.get('main').element;
  touch(main, 'touchstart', 100);
  touch(main, 'touchmove', 550);
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  touch(main, 'touchend', 550);
  expect(settings.find(resizer).exists()).toBe(true);
  expect(settings.findAll(shortcuts)).toHaveLength(2);
  expect(settings.get('aside').element.hasAttribute('inert')).toBe(false);
  expect(main.closest('[inert]')).toBeNull();
  await button('Codex').trigger('click');
  vi.stubGlobal('innerWidth', 390);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  expect(settings.get('main h2').text()).toBe('Codex');
  expect(main.closest('[inert]')).toBeNull();

  const archive = vi.spyOn(useProjectStore(), 'refreshArchive').mockResolvedValue(undefined);
  await modal.setProps({ connectionTarget: undefined, startArchived: true });
  expect(settings.get('main h2').text()).toBe('已归档内容');
  await modal.setProps({ open: false, startArchived: false });
  await modal.setProps({ open: true });
  expect(archive).toHaveBeenCalledTimes(1);
  expect(body().find(page + ' main').exists()).toBe(false);
});

it('AC-09c 备份列表遇到短时中断自动补读，等待时不显示空列表', async () => {
  await openFromApp();
  const read = vi.spyOn(mock.api, 'listBackups').mockRejectedValueOnce(responseError(0));
  await button('备份与恢复').trigger('click');
  await flushPromises();
  expect(useSettingsStore().isLoadingBackups).toBe(true);
  expect(body().text()).not.toContain('还没有备份');
  await vi.waitFor(() => expect(useSettingsStore().isLoadingBackups).toBe(false));
  expect(read).toHaveBeenCalledTimes(2);
});

it('SET-05 输入法和备份恢复确认分别处理 Esc，浏览器后退不执行恢复', async () => {
  const { router } = await openFromApp();
  const restore = vi.spyOn(useSettingsStore(), 'restoreBackup');
  await button('备份与恢复').trigger('click');
  await flushPromises();
  await button('立即备份').trigger('click');
  await flushPromises();
  const trigger = button('恢复此备份');
  (trigger.element as HTMLElement).focus();
  await trigger.trigger('click');
  await flushPromises();
  const confirm = '[aria-label="恢复我的备份"]';
  escape(true);
  await nextTick();
  expect(body().find(confirm).exists()).toBe(true);
  escape();
  await flushPromises();
  expect(body().find(confirm).exists()).toBe(false);
  expect(document.activeElement).toBe(trigger.element);
  await trigger.trigger('click');
  router.back();
  await flushPromises();
  expect(body().find(confirm).exists()).toBe(false);
  expect(body().find(page).exists()).toBe(false);
  expect(restore).not.toHaveBeenCalled();
});

it('SET-08 同址进入保留草稿参数，刷新后残留标记不能重开设置', async () => {
  const router = createTestRouter();
  const address = path + '?draft=temp#source';
  await router.push(address);
  const settings = useSettingsNavigation(router);
  await settings.open('archive');
  expect(router.currentRoute.value.fullPath).toBe(address);
  expect(router.options.history.state.curioSettings).toBeTruthy();
  const fresh = useSettingsNavigation(router);
  expect(fresh.visible.value).toBe(false);
  expect(router.options.history.state.curioSettings).toBeFalsy();
  expect(router.currentRoute.value.fullPath).toBe(address);
});

it('CU-01 打开工作区、唤回窗口和进入设置均请求后台检查', async () => {
  const auth = useAuthStore();
  if (auth.view?.state !== 'authenticated') throw new Error('需要本机管理员');
  auth.view.permissions.push('host.update');
  const update = vi.spyOn(auth.client, 'clientUpdate').mockRejectedValue(new Error('offline'));
  const { app } = await mountWorkspace();
  const checks = () => update.mock.calls.filter(([path]) => path === '/check');
  expect(checks()).toEqual([['/check', { automatic: true }]]);
  document.dispatchEvent(new Event('curio-activate'));
  expect(checks()).toHaveLength(2);
  await app.get(entry).trigger('click');
  await vi.waitFor(() => expect(checks()).toHaveLength(3));
  expect(body().find(page).exists()).toBe(true);
});

it.each(['到期', '稍后', '关闭', '占用', '隐藏'])('自动安装更新倒计时 · %s', async (scenario) => {
  const auth = useAuthStore();
  if (auth.view?.state !== 'authenticated') throw new Error('需要本机管理员');
  auth.view.permissions.push('host.update');
  const update = vi.spyOn(auth.client, 'clientUpdate').mockRejectedValue(new Error('offline'));
  await mountWorkspace();
  vi.useFakeTimers();
  try {
    const ready = {
      revision: 1,
      phase: 'ready',
      actions: ['prepare', 'claim_notice'],
      auto_install: scenario !== '关闭',
      candidate: { candidate_id: 'id', version: '1.0.0', upgrade_notes: '' },
    };
    const expires_at = new Date(Date.now() + 120_000).toISOString();
    const consent = { candidate_id: 'id', confirmation_id: 'token', expires_at };
    update
      .mockResolvedValueOnce(ready)
      .mockResolvedValueOnce({ lease_id: 'lease', expires_at })
      .mockResolvedValueOnce({});
    if (scenario === '占用')
      update.mockRejectedValueOnce(responseError(409, { code: 'UPDATE_BUSY' }));
    update.mockResolvedValueOnce(consent).mockResolvedValue({ ...ready, actions: ['prepare'] });
    document.dispatchEvent(new Event('curio-activate'));
    await flushPromises();
    const timer = () => body().find('[role="timer"]');
    const installs = () => update.mock.calls.filter(([path]) => path === '/install');
    if (scenario === '关闭') {
      expect(body().get('aside[role="status"]').text()).toContain('安装更新');
      expect(update.mock.calls.some(([path]) => path === '/prepare')).toBe(false);
    } else {
      if (scenario === '占用') {
        expect(timer().exists()).toBe(false);
        await vi.advanceTimersByTimeAsync(10_000);
      }
      expect(timer().text()).toBe('15');
      await vi.advanceTimersByTimeAsync(14_999);
      expect(timer().text()).toBe('1');
      expect(installs()).toHaveLength(0);
      if (scenario === '隐藏') {
        const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
        try {
          document.dispatchEvent(new Event('visibilitychange'));
          await vi.advanceTimersByTimeAsync(20_000);
          expect(timer().exists()).toBe(false);
          expect(installs()).toHaveLength(0);
        } finally {
          hidden.mockRestore();
        }
        update
          .mockResolvedValueOnce({ ...ready, actions: ['prepare'] })
          .mockResolvedValueOnce(consent);
        document.dispatchEvent(new Event('visibilitychange'));
        await flushPromises();
        expect(timer().text()).toBe('15');
      }
      if (scenario === '稍后') {
        await body().get('aside[role="status"] button').trigger('click');
      }
    }
    await vi.advanceTimersByTimeAsync(16_000);
    expect(timer().exists()).toBe(false);
    if (scenario === '稍后' || scenario === '关闭') expect(installs()).toHaveLength(0);
    else
      expect(installs()).toEqual([
        ['/install', { candidate_id: 'id', confirmation_id: 'token' }, expect.any(String)],
      ]);
  } finally {
    vi.useRealTimers();
  }
});

it('安装更新提示具体的任务和已加载的对话标题', async () => {
  const auth = useAuthStore();
  if (auth.view?.state !== 'authenticated') throw new Error('需要本机管理员');
  auth.view.permissions.push('host.update');
  const update = vi.spyOn(auth.client, 'clientUpdate').mockResolvedValue({
    revision: 1,
    phase: 'ready',
    actions: ['prepare'],
    candidate: { candidate_id: 'candidate', version: '1.0.0' },
  });
  const { app } = await mountWorkspace();
  const title = useBranchStore().branchesById['b-root'].title;
  update.mockRejectedValueOnce(
    await rejection(
      Response.json({
        code: 'UPDATE_BUSY',
        message: 'upstream',
        details: { reasons: ['approval'], branch_id: 'b-root' },
      }, { status: 409 }),
    ),
  );
  try {
    await app.get('button[aria-label="安装更新 v1.0.0"]').trigger('click');
    await flushPromises();
    const message = useToasts().items.at(-1)?.title;
    expect(message).toContain(title);
    expect(message).toContain('审批');
    expect(message).not.toContain('upstream');
  } finally {
    clearToasts();
  }
});

it('桌面端从浏览器入口下方进入独立更新页，进入和手动点击均检查', async () => {
  const auth = useAuthStore();
  if (auth.view?.state !== 'authenticated') throw new Error('需要本机管理员');
  auth.view.permissions.push('host.update');
  const update = vi
    .spyOn(auth.client, 'clientUpdate')
    .mockRejectedValueOnce(new Error('offline'))
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValue({
      revision: 1,
      phase: 'idle',
      actions: ['check', 'set_auto_install'],
      settings_revision: 3,
      auto_install: true,
      current_version: '1.0.0',
      auto_download: true,
      checking: false,
      check_result: 'current',
    });
  document.documentElement.setAttribute('data-curio-desktop', '');
  try {
    await openFromApp();
    await button('本地访问密码').trigger('click');
    await flushPromises();
    expect(body().find('[aria-label="客户端更新"]').exists()).toBe(false);
    const item = body().get('a[href="/app#curio-open-browser"] + button');
    expect(item.text()).toBe('检查更新');
    expect(body().text()).not.toContain('打开官网');
    update.mockClear();
    await item.trigger('click');
    await flushPromises();
    expect(update.mock.calls).toEqual([['/check', {}]]);
    const card = body().get('section[aria-label="客户端更新"]');
    expect(card.text()).toContain('自动下载更新');
    const site = card.get('button').element.nextElementSibling;
    expect(site?.textContent?.trim()).toBe('打开官网');
    expect(site?.getAttribute('href')).toBe('https://chat.curio.net.cn/');
    expect(site?.getAttribute('target')).toBe('_blank');
    await card.get('button').trigger('click');
    await flushPromises();
    expect(update).toHaveBeenCalledTimes(2);
    await button('本地访问密码').trigger('click');
    await item.trigger('click');
    await flushPromises();
    expect(update).toHaveBeenCalledTimes(3);
    const toggle = body().get('button[aria-label="自动安装更新"]');
    expect(toggle.attributes('aria-checked')).toBe('true');
    await toggle.trigger('click');
    expect(update).toHaveBeenLastCalledWith('', { auto_install: false, settings_revision: 3 });
  } finally {
    document.documentElement.removeAttribute('data-curio-desktop');
  }
});

it.each([false, true])('切换电脑的添加连接打开本机远程连接设置（已登录 %s）', async (signedIn) => {
  const machine = { machine_id: 'second', name: '另一台电脑', platform: 'linux' };
  const state = {
    enabled: signedIn,
    allow_inbound: false,
    name: '工作电脑',
    platform: 'macos',
    origin: 'https://relay.example.org',
    account: signedIn
      ? { username: 'Test_User', site_id: 'site', relay_account_id: 'user', login_id: 'session' }
      : undefined,
  };
  vi.stubGlobal('WebSocket', class { close = vi.fn(); });
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.endsWith('/state')) return Response.json(state);
    if (url.endsWith('/machines')) return Response.json({ items: [machine] });
    return Response.json({}, { status: 503 });
  });
  const router = createTestRouter();
  await router.push(path);
  const shell = mount(MachineShell, {
    attachTo: document.body,
    slots: { default: App },
    global: { plugins: [getActivePinia()!, router] },
  });
  await vi.waitFor(() => expect(shell.find('article').exists()).toBe(true));
  const switcher = shell.get('button[aria-label="切换电脑"]');
  expect(switcher.attributes('aria-expanded')).toBe('false');
  await switcher.get('[data-testid="brand-name"]').trigger('click');
  expect(switcher.attributes('aria-expanded')).toBe('true');
  const choices = () => shell.findAll('section[aria-label="切换电脑"] button');
  if (signedIn) {
    const menu = shell.get('section[aria-label="切换电脑"]');
    expect(menu.get('p').text()).toBe('Test_User');
    expect(choices()[0]!.text()).toContain('本机 · 工作电脑');
    expect(choices()[0]!.text()).toContain('macOS');
    expect(choices()[0]!.text()).not.toContain('—');
    expect(choices()[1]!.findAll('small').map((cell) => cell.text())).toEqual(['Linux', '—', '—']);
    await choices().find((b) => b.text().includes(machine.name))!.trigger('click');
    expect(shell.get('[role=tab][aria-selected=true]').text()).toBe('全部设备');
    expect(switcher.attributes('aria-expanded')).toBe('false');
    await shell.get('[aria-label="添加电脑"]').trigger('click');
  }
  expect(choices().at(-1)?.text()).toBe('通过手机/浏览器连接');
  const add = choices().at(-2)!;
  expect(add.text()).toBe('添加连接');
  await add.trigger('click');
  const field = signedIn ? '[aria-label="启用远程连接"]' : 'input[aria-label="中转服务器网址"]';
  await vi.waitFor(() => expect(body().find(`${page} ${field}`).exists()).toBe(true));
  expect(body().get(page + ' h2').text()).toBe('远程连接');
  if (signedIn) {
    expect(shell.get('[role=tab][aria-selected=true]').text()).toBe(`本机 · ${state.name}`);
    expect(shell.findAll('[role=tab]')).toHaveLength(3);
  }
  router.back();
  await flushPromises();
  expect(body().find(page).exists()).toBe(false);
  expect(router.currentRoute.value.fullPath).toBe(path);

  if (signedIn) {
    const [all, local, remote] = shell.findAll<HTMLButtonElement>('.machine-strip [role=tab]');
    for (const tab of [local!, all!, remote!]) {
      await shell.get(entry).trigger('click');
      await vi.waitFor(() => expect(body().find(page).exists()).toBe(true));
      tab.element.focus();
      await tab.trigger('click');
      await vi.waitFor(() => expect(body().find(page).exists()).toBe(false));
      expect(tab.attributes('aria-selected')).toBe('true');
      expect(document.activeElement).toBe(tab.element);
      expect(router.currentRoute.value.fullPath).toBe(path);
    }
  }
});

it('设置中按目录合并项目，跨筛选保留手选名称并批量导入', async () => {
  useSettingsStore().accountCapabilities = {
    harnesses: ['codex', 'opencode', 'antigravity', 'dsh'].map(mockHarness),
  };
  const store = useProjectStore();
  await store.refresh();
  mount(SettingsModal, { props: { open: true }, global: { plugins: [getActivePinia()!] } });
  await button('导入项目').trigger('click');
  const panel = () => body().get(page + ' section[aria-label="导入项目"]');
  const rows = () => panel().findAll('article');
  await vi.waitFor(() => expect(rows()).toHaveLength(2));
  const origins = rows()[1].get('[aria-label$="的 Harness"]');
  expect(origins.findAll('.harness-icon')).toHaveLength(2);
  expect(origins.find('button').exists()).toBe(false);
  expect(panel().text()).not.toContain('Harness（可选）');
  expect(rows()[1].find('[aria-expanded]').exists()).toBe(false);
  await rows()[1].get('input').setValue(false);
  expect(button('导入（1）').exists()).toBe(true);
  await button('全选').trigger('click');
  expect(panel().text()).not.toContain('不导入');
  const source = (name: string) => panel().get('button[aria-label^="' + name + '，命名优先级"]');
  await source('OpenCode').trigger('click');
  expect(rows()).toHaveLength(1);
  const current = () => rows()[0].get('button[aria-expanded]');
  expect(current().text()).toBe('官网');
  await current().trigger('click');
  const options = () => body().findAll('[aria-label$="的项目名"] button');
  await vi.waitFor(() => expect(options()).toHaveLength(2));
  expect(rows()[0].find('[aria-label$="的项目名"]').exists()).toBe(false);
  await options()[0].trigger('click');
  expect(current().attributes('aria-expanded')).toBe('false');
  expect(current().text()).toBe('site');
  await current().trigger('click');
  await vi.waitFor(() => expect(options()).toHaveLength(2));
  await source('OpenCode').trigger('keydown', { altKey: true, key: 'ArrowLeft' });
  expect(options().map((b) => b.text())).toEqual(['官网', 'site']);
  await button('全部').trigger('click');
  expect(current().text()).toBe('site');
  expect(panel().find('form').exists()).toBe(false);
  await button('导入（2）').trigger('click');
  await flushPromises();
  expect(rows()).toHaveLength(0);
  await store.refresh();
  expect(store.projects.slice(0, 2).map((p) => [p.title, p.development?.path])).toEqual([
    ['api', '/workspace/api'],
    ['site', '/workspace/site'],
  ]);
  clearToasts();
});

it('导入项目可预览、修改或清空预选，仅提交时按目录绑定写入会话', async () => {
  const store = useProjectStore();
  await store.refresh();
  mount(SettingsModal, { props: { open: true }, global: { plugins: [getActivePinia()!] } });
  await button('导入项目').trigger('click');
  const rows = () => body().findAll(page + ' section[aria-label="导入项目"] article');
  await vi.waitFor(() => expect(rows()).toHaveLength(2));
  const ids = ['1'.repeat(64), '2'.repeat(64)];
  const catalog = vi.spyOn(mock.api, 'catalog');
  const dev = vi
    .spyOn(mock.api, 'development')
    .mockImplementation(async <T,>(path: string, data: object) => {
      if (path.endsWith('/list')) {
        const id = (data as { import_id: string }).import_id;
        return {
          sessions: [
            {
              session_id: id,
              title: '历史会话',
              harness_id: 'codex',
              model: null,
              updated_at: '2026-12-31T09:00:00Z',
              count: null,
            },
          ],
          unavailable: [],
        } as T;
      }
      if (path.endsWith('/preview')) return { turns: [{ question: '问题', answer: '回答' }] } as T;
      return {
        imported: (data as { session_ids: string[] }).session_ids,
        skipped: [],
        failed: [],
      } as T;
    });
  const dialog = () => body().get('[role="dialog"][aria-label="导入会话"]');
  const picker = (i: number) =>
    rows()
      [i].findAll('button')
      .find((b) => b.text().startsWith('导入会话'))!;
  const open = async (i: number) => {
    await picker(i).trigger('click');
    await vi.waitFor(() => expect(dialog().findAll('article')).toHaveLength(1));
    expect(dev).toHaveBeenLastCalledWith(
      '/development/sessions/list',
      { import_id: ids[i] },
      expect.any(AbortSignal),
    );
  };
  const click = async (name: string) => {
    await dialog()
      .findAll('button')
      .find((el) => el.text() === name)!
      .trigger('click');
    await flushPromises();
  };
  await open(0);
  await click('历史会话');
  expect(dev).toHaveBeenLastCalledWith(
    '/development/sessions/preview',
    { import_id: ids[0], session_id: ids[0] },
    expect.any(AbortSignal),
  );
  await click('选中会话');
  await click('确定');
  expect(picker(0).text()).toBe('导入会话（1）');
  expect(picker(1).text()).toBe('导入会话');
  await open(0);
  await click('取消全选');
  await click('取消');
  expect(picker(0).text()).toBe('导入会话（1）');
  await open(1);
  await click('全选');
  await click('确定');
  await open(1);
  await click('取消全选');
  await click('确定');
  expect(picker(1).text()).toBe('导入会话');
  await open(1);
  await click('全选');
  await click('确定');
  const writes = () =>
    dev.mock.calls.filter(([path]) => path.endsWith('/import')).map(([, data]) => data);
  expect(writes()).toEqual([]);
  expect(catalog).not.toHaveBeenCalled();
  await button('导入（2）').trigger('click');
  await flushPromises();
  await store.refresh();
  expect(writes()).toEqual(
    ['/workspace/site', '/workspace/api'].map((path, i) => {
      const project = store.projects.find((p) => p.development?.path === path)!;
      return {
        project_id: project.id,
        development_id: project.development!.id,
        session_ids: [ids[i]],
      };
    }),
  );
  clearToasts();
});
