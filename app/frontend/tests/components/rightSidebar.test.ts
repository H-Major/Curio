import { DOMWrapper, flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { bindDirectory } from '@/lib/development';
import { useProjectStore } from '@/stores';
import { workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture();
const expand = 'header [aria-label="展开右侧栏"]';
const collapse = 'header [aria-label="收起右侧栏"]';
const selected = '[role="tab"][aria-selected="true"]';

it('opens empty chat materials without creating a session and closes the mobile drawer with Esc', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 390);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const { app, mock, router } = await workspace.open('/app');
  const read = vi.spyOn(mock.api, 'getBranchAttachments');
  const body = new DOMWrapper(document.body);
  await app.get(expand).trigger('click');
  const drawer = body.get('[role="dialog"][aria-label="会话右侧栏"]');
  expect(drawer.findAll('[role="tab"]').map((t) => t.text())).toEqual(['资料']);
  expect(router.currentRoute.value.name).toBe('home');
  expect(read).not.toHaveBeenCalled();
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
  await flushPromises();
  expect(drawer.element.isConnected).toBe(false);
  expect(app.get(expand).attributes('aria-expanded')).toBe('false');
});

it('shares the materials and directory shortcuts and keeps unsaved edits scoped to the binding', async () => {
  const { app, mock } = await workspace.open();
  const projects = useProjectStore();
  await bindDirectory(projects.current!, '/workspace/sample');
  await flushPromises();
  const request = vi.spyOn(mock.api, 'development');
  const body = new DOMWrapper(document.body);
  const tabs = () => app.findAll('[role="tab"]').map((tab) => tab.text());
  const editor = 'textarea[aria-label="sample.txt"]';
  expect(request).not.toHaveBeenCalled();
  await app.get(expand).trigger('click');
  expect(tabs()).toEqual(['文件系统', '终端', 'Git', '资料']);
  expect(app.get(selected).text()).toBe('Git');
  const panel = app.get('[role="tabpanel"]');
  await vi.waitFor(() => expect(panel.text()).toContain('当前目录'));
  const trees = panel.findAll('button').find((button) => button.text().startsWith('工作树'))!;
  expect(trees.attributes('aria-expanded')).toBe('true');
  await trees.trigger('click');
  expect(panel.text()).not.toContain('当前目录');
  expect(request).toHaveBeenCalledTimes(1);
  await app.get(collapse).trigger('click');
  const path = '[title="打开开发工具"]';
  await app.get(path).trigger('click');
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
  await vi.waitFor(() => expect(app.find(path).exists()).toBe(true));
  await app.get(path).trigger('click');
  await vi.waitFor(() =>
    expect(app.get<HTMLTextAreaElement>(editor).element.value).toBe('unsaved'),
  );
  await bindDirectory(projects.current!, '/workspace/other');
  await flushPromises();
  expect(app.get(selected).text()).toBe('Git');
  await app.get(path).trigger('click');
  await vi.waitFor(() => expect(app.find('[title="sample.txt"]').exists()).toBe(true));
  expect(app.find(editor).exists()).toBe(false);
});
