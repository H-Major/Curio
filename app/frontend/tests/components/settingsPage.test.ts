import { nextTick } from 'vue';
import { createPinia, setActivePinia } from 'pinia';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { createMemoryHistory, createRouter } from 'vue-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import App from '@/Workspace.vue';
import BranchWorkspaceView from '@/components/views/BranchWorkspaceView.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import { useSettingsNavigation } from '@/composables/useSettingsNavigation';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useRunStore, useSettingsStore } from '@/stores';

const page = '[data-testid="settings-page"]';
const resizer = '[data-testid="sidebar-resizer"]';
const entry = '[data-testid="sidebar-settings-section"] button';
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
async function openFromApp() {
  const router = createTestRouter();
  await router.push(path);
  const app = mount(App, { attachTo: document.body, global: { plugins: [router] } });
  await vi.waitFor(() => expect(app.find('article').exists()).toBe(true));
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
  setActivePinia(createPinia());
  mock = new MockCurioServer({ persist: false });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  await useSettingsStore().init();
  await useSettingsStore().confirmFirstUse();
});
afterEach(() => {
  useRunStore().disposeWs();
  mock.clearAllTimers();
  setTransportForTest(null);
  vi.unstubAllGlobals();
  HTMLElement.prototype.scrollIntoView = scroll;
});

it('SET-01、04 共享栏宽、隔离工作区，连续换页只后退一次并保留原对话', async () => {
  localStorage.setItem('curiotree.sidebar.width', '310');
  const { app, router, article } = await openFromApp();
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
  expect(localStorage.getItem('curiotree.sidebar.width')).toBe('320');
  await button('输入').trigger('click');
  await button('局域网访问').trigger('click');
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
  ).toBe('局域网访问');
  await button('返回应用').trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe(path);
  expect(body().find(page).exists()).toBe(false);
});

it('SET-09 导航名称前显示各自的单色图标，动态项使用通用图标', async () => {
  const harnesses = useSettingsStore().capabilities!.harnesses!;
  harnesses.push({ ...harnesses[0], harness_id: 'custom' });
  const dialog = mount(SettingsModal, { props: { open: true } });
  await flushPromises();
  const tabs = body().get('#harness-settings-tabs');
  expect(tabs.findAll('button').map((tab) => tab.text())).toEqual([
    'Codex', 'OpenCode', 'Antigravity', 'DeepSeek Harness', 'custom',
  ]);
  expect(dialog.findAllComponents(HarnessIcon).map((icon) => icon.props('harness'))).toEqual([
    'codex', 'opencode', 'antigravity', 'dsh',
  ]);
  for (const tab of tabs.findAll('button')) {
    const icon = tab.get('svg:first-child');
    expect(icon.attributes('aria-hidden')).toBe('true');
    expect(icon.attributes('width')).toBe('17');
  }
  await button('Codex').get('svg').trigger('click');
  expect(button('Codex').attributes('aria-current')).toBe('page');
});

it('SET-03、06 窄屏先显示内容，选择叶项收起抽屉，切换断点保留路径草稿', async () => {
  vi.stubGlobal('innerWidth', 959);
  mount(SettingsModal, {
    attachTo: document.body,
    props: { open: true, connectionTarget: 'codex' },
  });
  await flushPromises();
  const settings = body().get(page);
  const menu = settings.get('[aria-label="打开设置分类"]');
  const pathInput = '#codex-program-path';
  await settings.get(pathInput).setValue('/unsaved');
  expect(menu.attributes('aria-expanded')).toBe('false');
  await menu.trigger('click');
  await button('Harness 设置').trigger('click');
  expect(menu.attributes('aria-expanded')).toBe('true');
  await settings.get('[data-testid="settings-backdrop"]').trigger('click');
  expect(menu.attributes('aria-expanded')).toBe('false');
  await menu.trigger('click');
  await button('输入').trigger('click');
  expect(menu.attributes('aria-expanded')).toBe('false');
  await menu.trigger('click');
  await button('Harness 设置').trigger('click');
  await button('Codex').trigger('click');
  expect(menu.attributes('aria-expanded')).toBe('false');
  expect(settings.get('main h2').text()).toBe('Codex');
  expect(settings.findAll('main [data-section]')).toHaveLength(2);
  await menu.trigger('click');
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  expect(settings.find(resizer).exists()).toBe(true);
  expect(settings.find('[data-testid="settings-backdrop"]').exists()).toBe(false);
  expect(settings.get<HTMLInputElement>(pathInput).element.value).toBe('/unsaved');
});

it.each([
  ['Antigravity', 'antigravity', 'previewGoogle', 'verifyAntigravity'],
  ['DeepSeek Harness', 'dsh', 'dshImports', 'verifyDsh'],
] as const)(
  'SET-09 直达 %s 不触发授权或验证，切换分类保留程序路径，退出后清除',
  async (name, id, previewMethod, verifyMethod) => {
    const preview = vi.spyOn(mock.api, previewMethod);
    const verify = vi.spyOn(mock.api, verifyMethod);
    const dialog = mount(SettingsModal, { props: { open: true, connectionTarget: id } });
    const pathInput = '[aria-label="' + name + ' 程序路径"]';
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(button(name).attributes('aria-current')).toBe('page');
    const main = body().get('main');
    expect(main.get('h2').text()).toBe(name);
    expect(main.findAll('[data-section] > header h3').map((el) => el.text())).toEqual(['连接', '模型']);
    expect(main.text()).toContain('使用已有程序');
    expect(main.text()).not.toContain('一键安装');
    if (id === 'dsh') expect(main.get('[data-section="connection"] h4').text()).toBe('Deepseek Harness');
    expect(preview).not.toHaveBeenCalled();
    expect(verify).not.toHaveBeenCalled();
    await button('指定程序').trigger('click');
    await body().get(pathInput).setValue('/unsaved');
    await button('输入').trigger('click');
    await button(name).trigger('click');
    await flushPromises();
    expect(body().get<HTMLInputElement>(pathInput).element.value).toBe('/unsaved');
    await dialog.setProps({ open: false });
    await dialog.setProps({ open: true });
    await flushPromises();
    await button('指定程序').trigger('click');
    expect(body().get<HTMLInputElement>(pathInput).element.value).toBe('');
  },
);

it('SET-05 输入法和备份恢复确认分别处理 Esc，浏览器后退不执行恢复', async () => {
  const { router } = await openFromApp();
  const restore = vi.spyOn(useSettingsStore(), 'restoreBackup');
  await button('数据备份与恢复').trigger('click');
  await flushPromises();
  await button('立即备份').trigger('click');
  await flushPromises();
  const trigger = button('恢复此备份');
  (trigger.element as HTMLElement).focus();
  await trigger.trigger('click');
  const confirm = '[aria-label="确认恢复应用数据备份"]';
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
