import { mobileViewport } from '../mobileViewport';
import { DOMWrapper, flushPromises } from '@vue/test-utils';
import { effectScope, nextTick, ref } from 'vue';
import { expect, it, vi } from 'vitest';
import { tabView, terminalCommand, useSidebarTabs, type RightTab } from '@/composables/useSidebarTabs';
import { bindDirectory } from '@/lib/development';
import {
  rightSidebarWidthKey,
  useDevicePreferences,
} from '@/lib/devicePreferences';
import { useTimelineStore } from '@/stores/timeline';
import { useBranchStore, useProjectStore, useSettingsStore } from '@/stores';
import { readLocalPrefs } from '@/stores/settings';
import { touch } from '../touch';
import { deferred, workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture();
const expand = 'header [aria-label="展开右侧栏"]';
const collapse = 'header [aria-label="收起右侧栏"]';
const selected = '[role="tab"][aria-selected="true"]';

// jsdom 缺少 inert DOM 属性的布尔反射，Vue 会把 false 写成存在的 HTML 属性。
function installInertReflection() {
  const prototype = HTMLElement.prototype;
  const original = Object.getOwnPropertyDescriptor(prototype, 'inert');
  Object.defineProperty(prototype, 'inert', {
    configurable: true,
    get(this: HTMLElement) {
      return this.hasAttribute('inert');
    },
    set(this: HTMLElement, value: boolean) {
      this.toggleAttribute('inert', value);
    },
  });
  return () => {
    Reflect.deleteProperty(prototype, 'inert');
    if (original) Object.defineProperty(prototype, 'inert', original);
  };
}

it('MOB-05 follows a leftward drag from mobile chat and only opens after a committed swipe', async ({
  onTestFinished,
}) => {
  mobileViewport(390);
  onTestFinished(installInertReflection());
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const { app, router } = await workspace.open();
  const body = new DOMWrapper(document.body);
  const drawer = '[role="dialog"][aria-label="会话右侧栏"]';
  const panel = 'aside[aria-label="会话右侧栏"]';
  const chat = await vi.waitFor(
    () => app.get<HTMLElement>('[data-message-scroll]:not([inert] *)').element,
  );
  const originalRoute = router.currentRoute.value.fullPath;
  chat.focus();

  touch(chat, 'touchstart', 310);
  expect(touch(chat, 'touchmove', 300, 240).defaultPrevented).toBe(false);
  touch(chat, 'touchend', 300, 240);
  await nextTick();
  expect(body.find(panel).exists()).toBe(false);

  touch(chat, 'touchstart', 310);
  expect(touch(chat, 'touchmove', 232, 100, 250).defaultPrevented).toBe(true);
  await nextTick();
  const preview = body.get(panel).element.parentElement!;
  expect(preview.classList.contains('dragging')).toBe(true);
  expect(preview.style.getPropertyValue('--reveal')).toBe('0.2');
  expect(preview.hasAttribute('inert')).toBe(true);
  expect(body.find(drawer).exists()).toBe(false);
  expect(body.find('[data-testid="materials-drawer-mobile"]').exists()).toBe(false);
  expect(document.activeElement).toBe(chat);

  const rebound = deferred<void>();
  Object.defineProperty(body.get(panel).element, 'getAnimations', {
    value: () => [{ finished: rebound.promise }],
  });
  touch(chat, 'touchend', 232, 100, 300);
  await nextTick();
  expect(preview.dataset.motion).toBe('leave');
  expect(preview.classList.contains('dragging')).toBe(false);
  rebound.resolve();
  await flushPromises();
  expect(body.find(panel).exists()).toBe(false);

  touch(chat, 'touchstart', 310);
  touch(chat, 'touchmove', 130, 100, 250);
  await nextTick();
  const openingPanel = body.get(panel).element;
  touch(chat, 'touchend', 130, 100, 300);
  await flushPromises();
  expect(body.get(drawer).get(panel).element).toBe(openingPanel);
  expect(body.get(drawer).get(selected).text()).toBe('新标签页');
  expect(document.activeElement).toBe(body.get(drawer).element);
  expect(body.find('[aria-label="对话导航抽屉"]').exists()).toBe(false);
  expect(router.currentRoute.value.fullPath).toBe(originalRoute);
});

it('uses the same left swipe on new chat and withdraws it when the layout changes', async ({
  onTestFinished,
}) => {
  mobileViewport(390);
  onTestFinished(installInertReflection());
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const { app } = await workspace.open('/app');
  const body = new DOMWrapper(document.body);
  const panel = 'aside[aria-label="会话右侧栏"]';
  const blank = app.get('[data-testid="first-question-layout"]').element;

  touch(blank, 'touchstart', 310);
  touch(blank, 'touchmove', 130, 100, 250, false);
  await nextTick();
  expect(body.find(panel).exists()).toBe(true);
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  touch(blank, 'touchend', 130, 100, 300);
  await flushPromises();
  expect(body.find(panel).exists()).toBe(false);
  touch(blank, 'touchstart', 310);
  expect(touch(blank, 'touchmove', 130, 100, 250).defaultPrevented).toBe(false);
  touch(blank, 'touchend', 130, 100, 300);
  await flushPromises();
  expect(body.find(panel).exists()).toBe(false);
});

it('MOB-06 only shows the mobile toggle in directory sessions and keeps the materials shortcut', async ({
  onTestFinished,
}) => {
  mobileViewport(390);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const { app, router } = await workspace.open();
  const body = new DOMWrapper(document.body);
  expect(app.find(expand).exists()).toBe(false);
  await app.get('[data-testid="composer-toggle"]').trigger('click');
  await flushPromises();
  await body.get('[data-testid="composer-materials-trigger"]').trigger('click');
  const drawer = body.get('[role="dialog"][aria-label="会话右侧栏"]');
  expect(drawer.findAll('[role="tab"]').map((t) => t.text())).toEqual(['资料']);
  expect(drawer.find('[aria-label="关闭右侧栏"]').exists()).toBe(true);

  const panel = drawer.get('[role="tabpanel"]').element;
  const swipe = (x: number, y = 100) => {
    touch(panel, 'touchstart', 100);
    touch(panel, 'touchmove', x, y, 250);
    return touch(panel, 'touchend', x, y, 300);
  };
  expect(swipe(40).defaultPrevented).toBe(false);
  expect(swipe(112, 250).defaultPrevented).toBe(false);
  swipe(150);
  await flushPromises();
  expect(drawer.element.isConnected).toBe(true);
  expect(swipe(280).defaultPrevented).toBe(true);
  await flushPromises();
  expect(drawer.element.isConnected).toBe(false);
  expect(body.find('[aria-label="对话导航抽屉"]').exists()).toBe(false);

  await bindDirectory(useProjectStore().current!, '/workspace/sample');
  await flushPromises();
  await app.get(expand).trigger('click');
  const reopened = body.get('[role="dialog"][aria-label="会话右侧栏"]');
  expect(reopened.get(selected).text()).toBe('新标签页');
  const choices = reopened.findAll('[aria-label="选择工具"] button');
  expect(choices.map((item) => item.text())).toEqual(['文件系统', '终端', 'Git', '资料', '侧边聊天']);
  await choices[3].trigger('click');
  await reopened.get('[aria-label="新建标签页"]').trigger('click');
  await reopened.findAll('[aria-label="选择工具"] button')[3].trigger('click');
  expect(reopened.findAll('[role="tab"]')).toHaveLength(1);
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
  await flushPromises();
  expect(reopened.element.isConnected).toBe(false);
  expect(app.get(expand).attributes('aria-expanded')).toBe('false');
  await router.push('/app');
  await flushPromises();
  expect(app.find(expand).exists()).toBe(false);
});

it('MOB-06 hides the toggle on a bound project home and while opening a session', async ({
  onTestFinished,
}) => {
  mobileViewport(959);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const projects = useProjectStore();
  await projects.refresh();
  const project = await projects.command({
    kind: 'create_project',
    title: 'sample',
    working_directory: '/workspace/sample',
  });
  const { app } = await workspace.open('/projects/' + project.target_id);
  expect(app.get('[data-testid="home-workspace"]').find(expand).exists()).toBe(false);
  const create = 'header [aria-label="在当前项目中新建会话"]';
  await app.get(create).trigger('click');
  await flushPromises();
  expect(app.find(expand).exists()).toBe(true);
  await app.get(create).trigger('click');
  expect(app.get('[data-testid="pending-session"]').find(expand).exists()).toBe(false);
  await flushPromises();
  expect(app.find(expand).exists()).toBe(true);
});

it('shares the materials and directory shortcuts and keeps unsaved edits scoped to the binding', async () => {
  const { app, mock } = await workspace.open();
  const projects = useProjectStore();
  const shortcut = '[title="打开开发工具"]';
  expect(app.find(shortcut).exists()).toBe(false);
  const branch = useBranchStore().currentBranchId!;
  useTimelineStore().workspaces[branch] = {
    id: 'auto', project_id: projects.currentId, environment: 'Curio', path: '/work',
  };
  await nextTick();
  expect(app.find(shortcut).exists()).toBe(false);
  delete useTimelineStore().workspaces[branch];
  await bindDirectory(projects.current!, '/workspace/sample');
  await flushPromises();
  const request = vi.spyOn(mock.api, 'development');
  const body = new DOMWrapper(document.body);
  const tabs = () => app.findAll('[role="tab"]').map((tab) => tab.text());
  const editor = 'textarea[aria-label="sample.txt"]';
  expect(request).not.toHaveBeenCalled();
  await app.get(expand).trigger('click');
  expect(tabs()).toEqual(['新标签页']);
  expect(request).not.toHaveBeenCalled();
  await app.findAll('[aria-label="选择工具"] button')[2].trigger('click');
  expect(app.find('[aria-label="关闭右侧栏"]').exists()).toBe(false);
  expect(app.get(selected).text()).toBe('Git');
  const panel = app.get('[role="tabpanel"]');
  await vi.waitFor(() => expect(panel.find('[aria-label="本地分支"]').exists()).toBe(true));
  expect(panel.text().split('/workspace/sample')).toHaveLength(2);
  expect(panel.get('[title="origin/main"]').text()).toBe('origin');
  const trees = panel.findAll('button').find((button) => button.text().startsWith('工作树'))!;
  expect(trees.attributes('aria-expanded')).toBe('true');
  await trees.trigger('click');
  expect(panel.find('[title="origin/main"]').exists()).toBe(false);
  expect(panel.get<HTMLSelectElement>('[aria-label="本地分支"]').element.value).toBe('main');
  expect(request).toHaveBeenCalledTimes(1);
  await app.get(collapse).trigger('click');
  expect(app.get(shortcut).text()).toBe(`${projects.current!.title}·sample`);
  await app.get(shortcut).trigger('click');
  expect(app.get(selected).text()).toBe('文件系统');
  expect(body.find('[role="dialog"]').exists()).toBe(false);
  await vi.waitFor(() => expect(app.find('[title="sample.txt"]').exists()).toBe(true));
  await app.get('[title="sample.txt"]').trigger('click');
  await flushPromises();
  await app.get(editor).setValue('unsaved');
  await app.get('[data-testid="composer-toggle"]').trigger('click');
  await flushPromises();
  await body.get('[data-testid="composer-materials-trigger"]').trigger('click');
  await flushPromises();
  expect(app.get(selected).text()).toBe('资料');
  expect(app.get('[role="tabpanel"]').text()).not.toContain(mock.state.branches['b-root'].title);
  expect(app.findAll('[data-testid="material-list-item"]')).toHaveLength(2);
  await app.get(selected).trigger('keydown', { key: 'ArrowLeft' });
  expect(app.get<HTMLTextAreaElement>(editor).element.value).toBe('unsaved');
  await app.get(collapse).trigger('click');
  await app.get('#new-chat').trigger('click');
  await vi.waitFor(() => expect(projects.currentId).toBe('chats'));
  await app.get(expand).trigger('click');
  expect(tabs()).toEqual(['新标签页']);
  expect(app.get('[aria-label="选择工具"]').text()).toBe('资料');
  expect(app.find(editor).exists()).toBe(false);

  // 从另一个会话的项目菜单查看开发工具时，不能带入当前会话的资料。
  await app.get('[data-project-id="default"] [aria-haspopup="menu"]').trigger('click');
  await body
    .findAll('[role="menuitem"]')
    .find((button) => button.text() === '开发工具')!
    .trigger('click');
  const tools = body.get('[role="dialog"]');
  await tools.get('[aria-label="新建标签页"]').trigger('click');
  expect(tools.findAll('[aria-label="选择工具"] button').map((tab) => tab.text())).toEqual([
    '文件系统', '终端', 'Git',
  ]);
  await tools.get('[aria-label="关闭右侧栏"]').trigger('click');
  expect(projects.currentId).toBe('chats');
  await app.get('#branch-row-b-root').trigger('click');
  await vi.waitFor(() => expect(app.find(shortcut).exists()).toBe(true));
  await app.get(shortcut).trigger('click');
  await vi.waitFor(() =>
    expect(app.get<HTMLTextAreaElement>(editor).element.value).toBe('unsaved'),
  );
  await bindDirectory(projects.current!, '/workspace/other');
  await flushPromises();
  expect(app.get(shortcut).text()).toBe(`${projects.current!.title}·other`);
  expect(app.find(selected).exists()).toBe(false);
  await app.get(shortcut).trigger('click');
  await vi.waitFor(() => expect(app.find('[title="sample.txt"]').exists()).toBe(true));
  expect(app.find(editor).exists()).toBe(false);
});

it('ignores the legacy drawer preference on first send and restores only the opened conversation', async () => {
  useSettingsStore().localPrefs = readLocalPrefs('{"materialsDrawerOpen":true}');
  const { app, router, mock } = await workspace.open('/app');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  expect(app.find(expand).exists()).toBe(true);
  await app.get('[data-testid="composer-section"] textarea').setValue('新问题');
  await app.get('[data-testid="composer-send-button"]').trigger('click');
  await vi.waitFor(() => expect(submit).toHaveBeenCalled());
  await flushPromises();
  expect(router.currentRoute.value.name).toBe('branch');
  expect(app.find(expand).exists()).toBe(true);

  const conversation = router.currentRoute.value.fullPath;
  await app.get(expand).trigger('click');
  expect(app.find(collapse).exists()).toBe(true);
  await router.push('/trees/tree-recursion/branches/b-root');
  await flushPromises();
  expect(app.find(expand).exists()).toBe(true);
  await router.push(conversation);
  await flushPromises();
  expect(app.find(collapse).exists()).toBe(true);
});

it('keeps independent file tabs and restores each conversation even after folding the sidebar', async () => {
  const { app, router } = await workspace.open();
  await bindDirectory(useProjectStore().current!, '/workspace/sample');
  await flushPromises();
  const add = async (label: string) => {
    await app.get('[aria-label="新建标签页"]').trigger('click');
    const choices = app.findAll('[aria-label="选择工具"] button');
    await choices.find((button) => button.text() === label)!.trigger('click');
  };
  const file = '[title="sample.txt"]';
  const editor = 'textarea[aria-label="sample.txt"]';
  const value = () => app.get<HTMLTextAreaElement>(editor).element.value;
  await app.get(expand).trigger('click');
  await add('Git');
  await add('文件系统');
  await vi.waitFor(() => expect(app.find(file).exists()).toBe(true));
  await app.get(file).trigger('click');
  await flushPromises();
  await app.get(editor).setValue('first edit');
  await add('文件系统');
  await flushPromises();
  expect(app.find(editor).exists()).toBe(false);
  await app.get(file).trigger('click');
  await flushPromises();
  expect(value()).toBe('Mock');
  await add('Git');
  expect(app.findAll('[role="tab"]').map((item) => item.text())).toEqual(['Git', '文件系统', '文件系统 2']);
  await app.get(selected).trigger('keydown', { key: 'End' });
  await app.get(collapse).trigger('click');
  await flushPromises();
  await app.get(expand).trigger('click');
  await vi.waitFor(() => expect(value()).toBe('Mock'));
  await app.get(editor).setValue('second edit');
  await router.push('/trees/tree-recursion/branches/b-tco');
  await vi.waitFor(() => expect(app.find(expand).exists()).toBe(true));
  await app.get(expand).trigger('click');
  expect(app.get(selected).text()).toBe('新标签页');
  await add('资料');
  await app.get('[aria-label="关闭标签页「资料」"]').trigger('click');
  expect(app.find(expand).exists()).toBe(true);
  await app.get(expand).trigger('click');
  expect(app.get(selected).text()).toBe('新标签页');
  await router.push('/trees/tree-recursion/branches/b-root');
  await vi.waitFor(() => expect(value()).toBe('second edit'));
  expect(app.get(selected).text()).toBe('文件系统 2');
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
  await app.get('[aria-label="关闭标签页「文件系统 2」"]').trigger('click');
  expect(value()).toBe('second edit');
  await app.get('[aria-label="关闭标签页「文件系统 2」"]').trigger('click');
  expect(confirm).toHaveBeenCalledTimes(2);
  expect(value()).toBe('first edit');
  expect(JSON.stringify(localStorage)).not.toContain('first edit');
});

it('restores local tab positions without persisting command input or running a terminal', async () => {
  const key = ref('curio.sidebar.tabs.v1.test');
  const choices = ref<RightTab[]>(['files', 'terminal', 'git', 'materials']);
  const first = effectScope();
  const tabs = first.run(() => useSidebarTabs(key, choices))!;
  tabs.state.value.desktop = true;
  tabs.open('files', true);
  tabView(tabs.current.value).path = 'src/main.ts';
  tabs.open('terminal', true);
  tabs.current.value.terminalId = 'one';
  terminalCommand(tabs.current.value).value = 'draft command';
  tabs.open('terminal', true);
  tabs.current.value.terminalId = 'two';
  tabs.state.value.desktop = false;
  await nextTick();
  first.stop();
  expect(useDevicePreferences().read(key.value)).not.toContain('draft command');

  const second = effectScope();
  const restored = second.run(() => useSidebarTabs(key, choices))!;
  expect(restored.state.value.desktop).toBe(false);
  expect(restored.list.value.map((tab) => tab.kind)).toEqual(['files', 'terminal', 'terminal']);
  expect(restored.current.value.terminalId).toBe('two');
  restored.close();
  expect(restored.current.value.terminalId).toBe('one');
  restored.close();
  expect(tabView(restored.current.value).path).toBe('src/main.ts');
  restored.close();
  expect(restored.current.value.kind).toBe('new');
  second.stop();
});

it('resizes the right sidebar independently and only limits the visible width on smaller screens', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 1360);
  onTestFinished(() => {
    delete document.documentElement.dataset.curioSidebarWidth;
    vi.unstubAllGlobals();
  });
  const device = useDevicePreferences();
  document.documentElement.dataset.curioSidebarWidth = '280';
  device.write(rightSidebarWidthKey, '450');
  const { app, mock, router } = await workspace.open('/app');
  const read = vi.spyOn(mock.api, 'getBranchAttachments');
  await app.get(expand).trigger('click');
  expect(app.get(selected).text()).toBe('新标签页');
  expect(router.currentRoute.value.name).toBe('home');
  expect(read).not.toHaveBeenCalled();
  const handle = app.get('[aria-label="调整右侧栏宽度"]');
  expect(handle.attributes('aria-valuenow')).toBe('450');
  await handle.trigger('keydown', { key: 'ArrowLeft' });
  expect(device.read(rightSidebarWidthKey)).toBe('460');
  await handle.trigger('pointerdown', { button: 0, clientX: 900 });
  window.dispatchEvent(new MouseEvent('pointermove', { clientX: 800, buttons: 1 }));
  await flushPromises();
  expect(handle.attributes('aria-valuenow')).toBe('560');
  expect(device.read(rightSidebarWidthKey)).toBe('460');
  window.dispatchEvent(new MouseEvent('pointerup'));
  expect(device.read(rightSidebarWidthKey)).toBe('560');
  expect(document.documentElement.dataset.curioSidebarWidth).toBe('280');
  const resize = async (width: number) => {
    vi.stubGlobal('innerWidth', width);
    window.dispatchEvent(new Event('resize'));
    await flushPromises();
  };
  await resize(960);
  expect(Number(handle.attributes('aria-valuenow'))).toBeLessThan(560);
  await resize(390);
  expect(app.find('[aria-label="调整右侧栏宽度"]').exists()).toBe(false);
  expect(app.find(expand).exists()).toBe(false);
  await resize(1360);
  expect(app.find(collapse).exists()).toBe(true);
  expect(app.get('[aria-label="调整右侧栏宽度"]').attributes('aria-valuenow')).toBe('560');
});

it('expands the desktop right sidebar across the middle pane without changing the saved width', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 1360);
  onTestFinished(() => {
    delete document.documentElement.dataset.curioSidebarWidth;
    vi.unstubAllGlobals();
  });
  const device = useDevicePreferences();
  document.documentElement.dataset.curioSidebarWidth = '260';
  device.write(rightSidebarWidthKey, '450');
  const { app } = await workspace.open();
  const body = new DOMWrapper(document.body);
  const fullExpand = '[data-testid="right-sidebar-expand-toggle"]';
  const middlePane = '[data-testid="workspace-middle-pane"]';
  const aside = () => app.get('aside[aria-label="会话右侧栏"]');
  const navigation = app.get('header .sidebar-heading').element;
  const toggle = app.get<HTMLButtonElement>(expand);

  expect(app.find(fullExpand).exists()).toBe(false);
  toggle.element.focus();
  await toggle.trigger('click');
  expect(document.activeElement).toBe(app.get(collapse).element);
  expect(app.get(fullExpand).element.nextElementSibling).toBe(toggle.element);
  const expandIcon = app.get(fullExpand).get('svg').html();
  expect(app.get(fullExpand).attributes('aria-label')).toBe('展开右侧栏并收起对话');
  expect(app.get(fullExpand).attributes('aria-expanded')).toBe('false');
  expect(aside().attributes('style')).toContain('--sheet-width: 450px');
  expect(app.find('[aria-label="调整右侧栏宽度"]').exists()).toBe(true);
  expect(app.get(middlePane).attributes('inert')).toBeUndefined();

  await app.get(fullExpand).trigger('click');
  await flushPromises();
  expect(app.get(fullExpand).attributes('aria-label')).toBe('还原右侧栏并展开对话');
  expect(app.get(fullExpand).attributes('aria-expanded')).toBe('true');
  expect(app.get(fullExpand).get('svg').html()).not.toBe(expandIcon);
  expect(app.get(fullExpand).element.closest('header [inert]')).toBeNull();
  expect(aside().attributes('style')).toContain('--sheet-width: 100%');
  expect(app.find('[aria-label="调整右侧栏宽度"]').exists()).toBe(false);
  expect(app.get(middlePane).attributes('inert')).toBeDefined();
  expect(navigation.closest('header [inert]')).not.toBeNull();
  expect(app.get(collapse).element.closest('header [inert]')).toBeNull();
  expect(device.read(rightSidebarWidthKey)).toBe('450');

  await app.get(fullExpand).trigger('click');
  await flushPromises();
  expect(app.get(fullExpand).attributes('aria-label')).toBe('展开右侧栏并收起对话');
  expect(aside().attributes('style')).toContain('--sheet-width: 450px');
  expect(app.find('[aria-label="调整右侧栏宽度"]').exists()).toBe(true);
  expect(app.get(middlePane).attributes('inert')).toBeUndefined();
  expect(navigation.closest('header [inert]')).toBeNull();

  // 全宽态下直接收起右侧栏后重新展开，仍为全宽。
  await app.get(fullExpand).trigger('click');
  await flushPromises();
  await app.get(collapse).trigger('click');
  await flushPromises();
  expect(app.find('aside[aria-label="会话右侧栏"]').exists()).toBe(false);
  expect(app.get(middlePane).attributes('inert')).toBeUndefined();
  await app.get(expand).trigger('click');
  await flushPromises();
  expect(aside().attributes('style')).toContain('--sheet-width: 100%');
  expect(app.get(fullExpand).attributes('aria-expanded')).toBe('true');

  // 窄屏全屏抽屉与独立项目工具抽屉不显示该按钮，切到窄屏再切回桌面后恢复上次分栏。
  await app.get(fullExpand).trigger('click');
  await flushPromises();
  mobileViewport(390);
  window.dispatchEvent(new Event('resize'));
  await flushPromises();
  expect(body.find(fullExpand).exists()).toBe(false);

  vi.stubGlobal('innerWidth', 1360);
  window.dispatchEvent(new Event('resize'));
  await flushPromises();
  expect(aside().attributes('style')).toContain('--sheet-width: 450px');
  expect(app.get(fullExpand).attributes('aria-expanded')).toBe('false');

  await bindDirectory(useProjectStore().current!, '/workspace/sample');
  await flushPromises();
  await app.get('#new-chat').trigger('click');
  await flushPromises();
  await app.get('[data-project-id="default"] [aria-haspopup="menu"]').trigger('click');
  await body
    .findAll('[role="menuitem"]')
    .find((button) => button.text() === '开发工具')!
    .trigger('click');
  expect(body.get('[role="dialog"]').find(fullExpand).exists()).toBe(false);
});

it('SC-08 restores the side tab after leaving its conversation during creation',async()=>{
  const key=ref('curio.sidebar.tabs.v1.first');
  const tools=ref<RightTab[]>(['materials','side']);
  const scope=effectScope();
  const tabs=scope.run(()=>useSidebarTabs(key,tools))!;
  tabs.open('side',true);
  const tab=tabs.current.value;
  tab.source='b-root';
  const id=crypto.randomUUID();
  key.value='curio.sidebar.tabs.v1.second';
  tabs.bindSideId(tab,id);
  expect(tabs.current.value.kind).toBe('new');
  scope.stop();
  key.value='curio.sidebar.tabs.v1.first';
  const restored=effectScope();
  expect(restored.run(()=>useSidebarTabs(key,tools))!.current.value.sideId).toBe(id);
  restored.stop();
});
