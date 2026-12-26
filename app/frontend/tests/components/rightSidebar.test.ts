import { DOMWrapper, flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { bindDirectory } from '@/lib/development';
import {
  rightSidebarWidthKey,
  sidebarWidthKey,
  useDevicePreferences,
} from '@/lib/devicePreferences';
import { useProjectStore } from '@/stores';
import { touch } from '../touch';
import { workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture();
const expand = 'header [aria-label="展开右侧栏"]';
const collapse = 'header [aria-label="收起右侧栏"]';
const selected = '[role="tab"][aria-selected="true"]';

it('MOB-06 only shows the mobile toggle in directory sessions and keeps the materials shortcut', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 390);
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
  expect(reopened.get(selected).text()).toBe('Git');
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
  vi.stubGlobal('innerWidth', 959);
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
  await bindDirectory(projects.current!, '/workspace/sample');
  await flushPromises();
  const request = vi.spyOn(mock.api, 'development');
  const body = new DOMWrapper(document.body);
  const tabs = () => app.findAll('[role="tab"]').map((tab) => tab.text());
  const editor = 'textarea[aria-label="sample.txt"]';
  expect(request).not.toHaveBeenCalled();
  await app.get(expand).trigger('click');
  expect(tabs()).toEqual(['文件系统', '终端', 'Git', '资料']);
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
  await app.get(selected).trigger('keydown', { key: 'ArrowRight' });
  expect(app.get<HTMLTextAreaElement>(editor).element.value).toBe('unsaved');
  await app.get(collapse).trigger('click');
  await app.get('#new-chat').trigger('click');
  await vi.waitFor(() => expect(projects.currentId).toBe('chats'));
  await app.get(expand).trigger('click');
  expect(tabs()).toEqual(['资料']);
  expect(app.get(selected).text()).toBe('资料');
  expect(app.find(editor).exists()).toBe(false);

  // 从另一个会话的项目菜单查看开发工具时，不能带入当前会话的资料。
  await app.get('[data-project-id="default"] [aria-haspopup="menu"]').trigger('click');
  await body
    .findAll('[role="menuitem"]')
    .find((button) => button.text() === '开发工具')!
    .trigger('click');
  const tools = body.get('[role="dialog"]');
  expect(tools.findAll('[role="tab"]').map((tab) => tab.text())).toEqual([
    '文件系统',
    '终端',
    'Git',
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
  expect(app.get(selected).text()).toBe('Git');
  await app.get(shortcut).trigger('click');
  await vi.waitFor(() => expect(app.find('[title="sample.txt"]').exists()).toBe(true));
  expect(app.find(editor).exists()).toBe(false);
});

it('resizes the right sidebar independently and only limits the visible width on smaller screens', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 1360);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const device = useDevicePreferences();
  device.write(sidebarWidthKey, '280');
  device.write(rightSidebarWidthKey, '450');
  const { app, mock, router } = await workspace.open('/app');
  const read = vi.spyOn(mock.api, 'getBranchAttachments');
  await app.get(expand).trigger('click');
  expect(app.get(selected).text()).toBe('资料');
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
  expect(device.read(sidebarWidthKey)).toBe('280');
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
    vi.unstubAllGlobals();
  });
  const device = useDevicePreferences();
  device.write(sidebarWidthKey, '260');
  device.write(rightSidebarWidthKey, '450');
  const { app } = await workspace.open();
  const body = new DOMWrapper(document.body);
  const fullExpand = '[data-testid="right-sidebar-expand-toggle"]';
  const middlePane = '[data-testid="workspace-middle-pane"]';
  const aside = () => app.get('aside[aria-label="会话右侧栏"]');
  const navigation = app.get('[data-testid="view-mode-toggle"]').element;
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

  // 全宽态下直接收起右侧栏后重新展开，应回到原分栏宽度。
  await app.get(fullExpand).trigger('click');
  await flushPromises();
  await app.get(collapse).trigger('click');
  await flushPromises();
  expect(app.find('aside[aria-label="会话右侧栏"]').exists()).toBe(false);
  expect(app.get(middlePane).attributes('inert')).toBeUndefined();
  await app.get(expand).trigger('click');
  await flushPromises();
  expect(aside().attributes('style')).toContain('--sheet-width: 450px');
  expect(app.get(fullExpand).attributes('aria-expanded')).toBe('false');

  // 窄屏全屏抽屉与独立项目工具抽屉不显示该按钮，切到窄屏再切回桌面后恢复分栏。
  await app.get(fullExpand).trigger('click');
  await flushPromises();
  vi.stubGlobal('innerWidth', 390);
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
