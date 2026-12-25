import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { responseError } from '@/api/errors';
import DirectoryPicker from '@/components/development/DirectoryPicker.vue';
import SourceEditor from '@/components/development/SourceEditor.vue';
import GitPanel from '@/components/development/GitPanel.vue';
import RunDetails from '@/components/development/RunDetails.vue';
import { workspacePinia } from '../workspaceAccount';
import { mockGitStatus } from '@/api/mock/gitPanel';
import type { Project } from '@/types/api';

const development = vi.hoisted(() => vi.fn());
vi.mock('@/api/transport', () => ({ getApiClient: () => ({ development }) }));
enableAutoUnmount(afterEach);
beforeEach(() => {
  development.mockReset();
  vi.useFakeTimers();
});
afterEach(() => vi.useRealTimers());

const picker = () => mount(DirectoryPicker, { global: { stubs: { teleport: true } } });
const listing = (path: string, ...names: string[]) => ({
  path,
  parent: '/',
  environment: 'Linux',
  entries: names.map((name) => ({ name, folder: true })),
  next_offset: null,
});
const project: Project = {
  id: 'p',
  title: 'demo',
  state: 'active',
  archived_at: null,
  tree_count: 0,
  branch_count: 0,
  created_at: '',
  updated_at: '',
  development: { id: 'd', path: '/work', environment: 'Linux' },
};

it('DEV-12 shows the latest run output on each open and preserves upward scrolling', async ({
  onTestFinished,
}) => {
  const height = vi
    .spyOn(Element.prototype, 'scrollHeight', 'get')
    .mockImplementation(function (this: Element) {
      return (this.textContent?.length ?? 0) * 20;
    });
  onTestFinished(() => height.mockRestore());
  let finish!: (page: unknown) => void;
  development.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const view = mount(RunDetails, { props: { run: 'demo', active: false } });
  const toggle = () => view.get('button').trigger('click');
  const output = () => view.get('pre').element;
  await toggle();
  finish({ data: 'first', cursor: 5, questions: [], done: false });
  await flushPromises();
  expect(output().scrollTop).toBe(output().scrollHeight);
  finish({ data: 'next', cursor: 9, questions: [], done: false });
  await flushPromises();
  expect(output().scrollTop).toBe(output().scrollHeight);
  output().scrollTop = 10;
  finish({ data: 'last', cursor: 13, questions: [], done: true });
  await flushPromises();
  expect(output().scrollTop).toBe(10);
  await toggle();
  await toggle();
  await flushPromises();
  expect(output().textContent).toContain('last');
  expect(output().scrollTop).toBe(output().scrollHeight);
});

it('DEV-12 keeps the directory visible through transient failures and reports a confirmed path error', async () => {
  development
    .mockRejectedValueOnce(responseError(0))
    .mockResolvedValueOnce(listing('/work', 'src'))
    .mockRejectedValueOnce(responseError(504))
    .mockResolvedValueOnce(listing('/work/src', 'lib'))
    .mockRejectedValueOnce(responseError(409, { code: 'PATH_UNAVAILABLE' }));
  const view = picker();
  await flushPromises();
  expect(view.find('[role=status]').exists()).toBe(true);
  expect(view.find('[role=alert]').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1000);
  const list = () => view.get('[aria-label="部署机目录"]');
  await list().get('button').trigger('click');
  await flushPromises();
  expect(list().text()).toContain('src');
  expect(list().attributes('aria-busy')).toBe('true');
  expect(view.find('[role=alert]').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1000);
  expect(list().text()).toContain('lib');
  expect(list().attributes('aria-busy')).toBe('false');
  await list().get('button').trigger('click');
  await flushPromises();
  expect(view.get('[role=alert]').text()).toBeTruthy();
  await vi.advanceTimersByTimeAsync(15000);
  expect(development).toHaveBeenCalledTimes(5);
});

it('DEV-12 ignores late folders and stops recovery on close', async () => {
  let finish!: (page: unknown) => void;
  development
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValueOnce(listing('/new', 'chosen'))
    .mockRejectedValue(responseError(0));
  const view = picker();
  const input = view.get('input');
  await input.setValue('/new');
  await view.get('form').trigger('submit');
  await flushPromises();
  finish(listing('/old', 'old'));
  await flushPromises();
  expect(input.element.value).toBe('/new');
  expect(view.text()).toContain('chosen');
  await view.get('form').trigger('submit');
  await flushPromises();
  view.unmount();
  await vi.advanceTimersByTimeAsync(30000);
  expect(development).toHaveBeenCalledTimes(3);
});

it('DEV-12 checks the created folder without submitting mkdir again', async () => {
  development
    .mockResolvedValueOnce(listing('/work'))
    .mockRejectedValueOnce(responseError(0))
    .mockResolvedValueOnce(listing('/work/new'));
  const view = picker();
  await flushPromises();
  await view.get('[title="新建文件夹"]').trigger('click');
  await view.get('[aria-label="文件夹名称"]').setValue('new');
  await view.findAll('form')[1].trigger('submit');
  await flushPromises();
  expect(development.mock.calls.map(([url]) => url)).toEqual([
    '/development/directories/list',
    '/development/directories',
    '/development/directories/list',
  ]);
  expect(view.get('input').element.value).toBe('/work/new');
  expect(view.find('[role=alert]').exists()).toBe(false);
});

it('DEV-12 preserves a mobile edit while checking an uncertain save and never resends it', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 390);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const edited = '    ' + 'a'.repeat(200);
  development
    .mockResolvedValueOnce({ entries: [{ name: 'code.py', folder: false }], next_offset: null })
    .mockResolvedValueOnce({ text: 'before', revision: '1' })
    .mockRejectedValueOnce(responseError(0))
    .mockRejectedValueOnce(responseError(503))
    .mockResolvedValueOnce({ text: edited, revision: '2' });
  const view = mount(SourceEditor, {
    props: { project },
    global: { plugins: [workspacePinia()] },
  });
  await flushPromises();
  await view.get('ul button').trigger('click');
  await flushPromises();
  const input = view.get('textarea');
  expect(input.element.wrap).toBe('soft');
  await input.setValue(edited);
  await input.trigger('keydown', { key: 's', ctrlKey: true });
  await flushPromises();
  expect(development.mock.calls[2][1].text).toBe(edited);
  expect(view.find('[role=alert]').exists()).toBe(false);
  await input.setValue('next change');
  await vi.advanceTimersByTimeAsync(1500);
  expect(input.element.value).toBe('next change');
  expect(view.emitted('dirty')?.at(-1)).toEqual([true]);
  expect(development.mock.calls.map(([, body]) => body.action)).toEqual([
    'list',
    'read',
    'save',
    'read',
    'read',
  ]);
});

it('DEV-12 recovers Git status and verifies an uncertain branch switch with reads only', async () => {
  const info = { ...mockGitStatus('/work'), branches: ['main', 'test'], changes: [] };
  development
    .mockRejectedValueOnce(responseError(0))
    .mockResolvedValueOnce(info)
    .mockRejectedValueOnce(responseError(0))
    .mockResolvedValueOnce({ ...info, branch: 'test', upstream: 'origin/test' });
  const view = mount(GitPanel, { props: { project, dirty: false } });
  await vi.advanceTimersByTimeAsync(1000);
  await view.get('select').setValue('test');
  await view
    .findAll('button')
    .find((b) => b.text() === '切换分支')!
    .trigger('click');
  await flushPromises();
  expect(view.get<HTMLSelectElement>('select').element.value).toBe('test');
  expect(view.get('[title="origin/test"]').text()).toBe('origin');
  expect(development.mock.calls.map(([, body]) => body.action)).toEqual([
    'status',
    'status',
    'switch',
    'status',
  ]);
});

it('DEV-13 merges the current worktree with its branch and preserves distinct upstream and sibling paths', async () => {
  const info = mockGitStatus('/work');
  info.upstream = 'origin/release/main';
  info.worktrees.push({ path: '/worker', branch: 'topic', head: info.head });
  development.mockResolvedValueOnce(info);
  const view = mount(GitPanel, {
    props: {
      project: { ...project, development: { ...project.development!, path: '/work/src' } },
      dirty: true,
    },
    global: { plugins: [workspacePinia()] },
  });
  await flushPromises();
  expect(view.text()).toContain('origin/release/main');
  expect(view.findAll('article').map((item) => item.text())).toEqual([
    expect.stringContaining('topic'),
  ]);
  const targets = view.findAll('button').filter((button) => button.text() === '设为项目目录');
  expect(targets).toHaveLength(2);
  expect(targets.every((button) => button.element.disabled)).toBe(true);
  await view.setProps({ dirty: false });
  await targets[0].trigger('click');
  await targets[1].trigger('click');
  expect(view.emitted('worktree')).toEqual([['/work'], ['/worker']]);
  await view.get('[aria-label="新建工作树"]').trigger('click');
  expect(view.find('[aria-label="新分支名"]').exists()).toBe(true);
  expect(development).toHaveBeenCalledTimes(1);
});

it('DEV-13 reads only the selected side of a file and pages history once per HEAD', async () => {
  const info = mockGitStatus('/work');
  info.changes.push({ path: 'conflict.ts', xy: 'UU', original_path: '' });
  development.mockResolvedValueOnce(info);
  const view = mount(GitPanel, {
    props: { project, dirty: false },
    global: { plugins: [workspacePinia()] },
  });
  const button = (title: string) => view.findAll('button').find((b) => b.text().includes(title))!;
  await flushPromises();
  expect(development).toHaveBeenCalledTimes(1);
  expect(view.findAll('[aria-label="冲突 conflict.ts"]')).toHaveLength(1);
  expect(view.findAll('[aria-label="修改 src/main.ts"]')).toHaveLength(2);
  development.mockResolvedValueOnce({
    text: '@@ -3,1 +4,2 @@\n-one\n+two\n+three\n@@ -23 +25 @@\n context\n',
    truncated: false,
  });
  await view.findAll('[aria-label="修改 src/main.ts"]')[1].trigger('click');
  await flushPromises();
  expect(development.mock.calls.at(-1)![1]).toMatchObject({
    action: 'diff',
    path: 'src/main.ts',
    scope: 'unstaged',
  });
  const rows = view.get('[aria-label="文件差异"]').text();
  expect(rows).toContain('3-one');
  expect(rows).toContain('5+three');
  expect(rows).toContain('2325 context');
  await view.get('[aria-label="返回更改列表"]').trigger('click');
  const commit = { title: 'first', hash: 'abc', author: 'demo', date: '2026-01-01' };
  development.mockResolvedValueOnce({ commits: [commit], next_offset: 20 });
  await button('提交历史').trigger('click');
  await flushPromises();
  expect(view.text()).toContain('first');
  await button('提交历史').trigger('click');
  await button('提交历史').trigger('click');
  expect(development).toHaveBeenCalledTimes(3);
  development.mockResolvedValueOnce({
    commits: [{ ...commit, title: 'second' }],
    next_offset: null,
  });
  await button('显示更早').trigger('click');
  await flushPromises();
  expect(development.mock.calls.at(-1)![1]).toMatchObject({
    action: 'history',
    revision: info.head,
    offset: 20,
  });
  expect(view.text()).toContain('second');
  development.mockResolvedValueOnce({ unchanged: true });
  await view.get('[title="刷新 Git 状态"]').trigger('click');
  await flushPromises();
  expect(development.mock.calls.at(-1)![1]).toMatchObject({ action: 'status', revision: info.revision });
  expect(view.text()).toContain('second');
  development.mockResolvedValueOnce({ ...info, head: '' });
  await view.get('[title="刷新 Git 状态"]').trigger('click');
  await flushPromises();
  expect(view.text()).not.toContain('first');
  expect(view.text()).not.toContain('second');
});

it('DEV-13 limits mounted rows and keeps the last file and wrapped diff lines reachable', async ({
  onTestFinished,
}) => {
  const height = vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(400);
  onTestFinished(() => height.mockRestore());
  const changes = Array.from({ length: 1000 }, (_, i) => ({
    path: `src/${i}.ts`,
    xy: '.M',
    original_path: '',
  }));
  development.mockResolvedValueOnce({ ...mockGitStatus('/work'), changes });
  const view = mount(GitPanel, {
    attachTo: document.body,
    props: { project, dirty: false },
    global: { plugins: [workspacePinia()] },
  });
  await flushPromises();
  expect(view.find('[aria-label="修改 src/0.ts"]').exists()).toBe(true);
  expect(view.findAll('button').length).toBeLessThan(100);
  const scroller = view.get('[role="group"]').element;
  scroller.scrollTop = Number.MAX_SAFE_INTEGER;
  scroller.dispatchEvent(new Event('scroll'));
  await flushPromises();
  const wrapped = '+' + 'a'.repeat(2000);
  const lineHeight = vi
    .spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
    .mockImplementation(function (this: HTMLElement) {
      return this.textContent?.includes(wrapped) ? 1100 : 22;
    });
  onTestFinished(() => lineHeight.mockRestore());
  development.mockResolvedValueOnce({
    text: ['@@ -0,0 +1,1000 @@', wrapped, ...changes.slice(1).map((c) => '+' + c.path)].join('\n'),
    truncated: false,
  });
  await view.get('[aria-label="修改 src/999.ts"]').trigger('click');
  await flushPromises();
  const diff = view.get('[aria-label="文件差异"]');
  diff.element.scrollTop = 800;
  await diff.trigger('scroll');
  expect(diff.text()).toContain('1' + wrapped);
  expect(diff.text()).not.toContain('+src/999.ts');
  diff.element.scrollTop = Number.MAX_SAFE_INTEGER;
  await diff.trigger('scroll');
  expect(diff.text()).toContain('1000+src/999.ts');
});
