import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { responseError } from '@/api/errors';
import DirectoryPicker from '@/components/development/DirectoryPicker.vue';
import SourceEditor from '@/components/development/SourceEditor.vue';
import GitPanel from '@/components/development/GitPanel.vue';
import RunDetails from '@/components/development/RunDetails.vue';
import { buildGitTreeIndex, resolveGitTreeEntry } from '@/engine/gitPanel';
import { fileTreeWidthKey, useDevicePreferences } from '@/lib/devicePreferences';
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
  const button = view.get('button');
  const icon = button.get('svg');
  expect(icon.find('rect').exists()).toBe(true);
  expect(icon.attributes('fill')).toBe('none');
  expect(icon.classes()).toContain('text-[var(--run-details-icon)]');
  expect(button.classes()).toContain('text-[var(--text-secondary)]');
  const toggle = () => button.trigger('click');
  const output = () => view.get('pre').element;
  await toggle();
  expect(button.classes()).toContain('text-[var(--text-primary)]');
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

it('DEV-12 preserves edits with soft wrapping on mobile and desktop while checking an uncertain save', async ({
  onTestFinished,
}) => {
  vi.stubGlobal('innerWidth', 1280);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const edited = '    ' + 'a'.repeat(200);
  const reads = [
    () => Promise.resolve({ text: 'before', revision: '1' }),
    () => Promise.reject(responseError(503)),
    () => Promise.resolve({ text: edited, revision: '2' }),
  ];
  development.mockImplementation((_url: string, body: { action: string }) => {
    if (body.action === 'list')
      return Promise.resolve({ entries: [{ name: 'code.py', folder: false }], next_offset: null });
    if (body.action === 'tree_status')
      return Promise.resolve({
        repository: false,
        revision: '',
        changes: [],
        ignored: [],
        truncated: false,
      });
    if (body.action === 'read') return reads.shift()!();
    if (body.action === 'save') return Promise.reject(responseError(0));
    throw new Error('unexpected ' + body.action);
  });
  const view = mount(SourceEditor, {
    props: { project },
    global: { plugins: [workspacePinia()] },
  });
  await flushPromises();
  await view.get('ul button').trigger('click');
  await flushPromises();
  const input = view.get('textarea');
  expect(input.element.wrap).toBe('soft');
  vi.stubGlobal('innerWidth', 390);
  window.dispatchEvent(new Event('resize'));
  await flushPromises();
  expect(input.element.wrap).toBe('soft');
  await input.setValue(edited);
  await input.trigger('keydown', { key: 's', ctrlKey: true });
  await flushPromises();
  const saveCall = development.mock.calls.find(([, body]) => body.action === 'save')!;
  expect(saveCall[1].text).toBe(edited);
  expect(view.find('[role=alert]').exists()).toBe(false);
  await input.setValue('next change');
  await vi.advanceTimersByTimeAsync(1500);
  expect(input.element.value).toBe('next change');
  expect(view.emitted('dirty')?.at(-1)).toEqual([true]);
  expect(
    development.mock.calls
      .map(([, body]) => body.action)
      .filter((action) => action !== 'tree_status'),
  ).toEqual(['list', 'read', 'save', 'read', 'read']);
});

it('DEV-12 colors Git folders and files by status and stays neutral outside Git repositories', async () => {
  const index = buildGitTreeIndex(
    [
      { path: 'conflict/a.ts', xy: 'UU', original_path: '' },
      { path: 'conflict/new.ts', xy: '??', original_path: '' },
      { path: 'src/mod.ts', xy: '.M', original_path: '' },
      { path: 'src/sub/added.ts', xy: 'A.', original_path: '' },
      { path: 'moved/to.ts', xy: 'R.', original_path: 'old/from.ts' },
      { path: 'dist/keep.txt', xy: '.M', original_path: '' },
    ],
    ['node_modules/', 'dist/', '.env'],
  );
  expect(resolveGitTreeEntry(index, 'conflict', true)?.tone).toBe('danger');
  expect(resolveGitTreeEntry(index, 'src', true)?.tone).toBe('warning');
  expect(resolveGitTreeEntry(index, 'src/sub', true)?.tone).toBe('success');
  expect(resolveGitTreeEntry(index, 'moved', true)?.tone).toBe('accent');
  expect(resolveGitTreeEntry(index, 'old', true)?.tone).toBe('warning');
  expect(resolveGitTreeEntry(index, 'node_modules', true)?.tone).toBe('muted');
  expect(resolveGitTreeEntry(index, 'node_modules/pkg/index.js', false)?.tone).toBe('muted');
  expect(resolveGitTreeEntry(index, 'dist', true)?.tone).toBe('warning');
  expect(resolveGitTreeEntry(index, 'dist/keep.txt', false)?.tone).toBe('warning');
  expect(resolveGitTreeEntry(index, 'dist/other.js', false)?.tone).toBe('muted');

  let saved = false;
  development.mockImplementation((_url: string, body: { action: string; path?: string }) => {
    if (body.action === 'list') {
      if (!body.path)
        return Promise.resolve({
          entries: [
            { name: 'docs', folder: true },
            { name: 'node_modules', folder: true },
            { name: 'src', folder: true },
            { name: 'clean.ts', folder: false },
            { name: 'notes.md', folder: false },
          ],
          next_offset: null,
        });
      if (body.path === 'docs')
        return Promise.resolve({
          entries: [{ name: 'guide.md', folder: false }],
          next_offset: null,
        });
      if (body.path === 'node_modules')
        return Promise.resolve({
          entries: [{ name: 'dep.js', folder: false }],
          next_offset: null,
        });
    }
    if (body.action === 'tree_status') {
      return Promise.resolve({
        repository: true,
        revision: saved ? 'rev-2' : 'rev-1',
        changes: [
          { path: 'docs/guide.md', xy: 'A.', original_path: '' },
          { path: 'src/app.ts', xy: '.M', original_path: '' },
          { path: 'notes.md', xy: '??', original_path: '' },
          ...(saved ? [{ path: 'clean.ts', xy: '.M', original_path: '' }] : []),
        ],
        ignored: ['node_modules/'],
        truncated: false,
      });
    }
    if (body.action === 'read') return Promise.resolve({ text: 'v1', revision: 'r1' });
    if (body.action === 'save') {
      saved = true;
      return Promise.resolve({ revision: 'r2' });
    }
    throw new Error('unexpected ' + body.action);
  });

  const view = mount(SourceEditor, {
    props: { project },
    global: { plugins: [workspacePinia()] },
  });
  await flushPromises();

  const row = (prefix: string) =>
    view.findAll('ul button').find((b) => b.attributes('title')?.startsWith(prefix))!;
  expect(row('docs').get('span').classes()).toContain('text-[var(--status-success)]');
  expect(row('src').get('span').classes()).toContain('text-[var(--status-warning)]');
  expect(row('node_modules').classes()).toContain('text-[var(--text-muted)]');
  expect(row('notes.md').get('span').classes()).toContain('text-[var(--status-success)]');
  expect(row('notes.md').text()).toContain('U');
  expect(row('clean.ts').get('span').classes()).not.toContain('text-[var(--status-warning)]');

  // Expand folders and verify child colors (added file + inherited ignored child)
  await row('docs').trigger('click');
  await row('node_modules').trigger('click');
  await flushPromises();
  expect(row('guide.md').get('span').classes()).toContain('text-[var(--status-success)]');
  expect(row('guide.md').text()).toContain('A');
  expect(row('dep.js').classes()).toContain('text-[var(--text-muted)]');

  // Save a previously clean file and verify tree_status refreshes with previous revision
  await row('clean.ts').trigger('click');
  await flushPromises();
  await view.get('textarea').setValue('v2');
  await view.get('textarea').trigger('keydown', { key: 's', ctrlKey: true });
  await flushPromises();
  expect(row('clean.ts').classes()).toContain('bg-[var(--accent-primary-soft)]');
  expect(row('clean.ts').get('span').classes()).toContain('text-[var(--status-warning)]');
  expect(
    development.mock.calls.filter(([, body]) => body.action === 'tree_status').at(-1)![1].revision,
  ).toBe('rev-1');

  // Non-Git directory renders without Git colors or errors
  development.mockReset();
  development.mockImplementation((_url: string, body: { action: string }) => {
    if (body.action === 'list')
      return Promise.resolve({ entries: [{ name: 'plain.txt', folder: false }], next_offset: null });
    if (body.action === 'tree_status')
      return Promise.resolve({
        repository: false,
        revision: '',
        changes: [],
        ignored: [],
        truncated: false,
      });
    throw new Error('unexpected ' + body.action);
  });
  const plain = mount(SourceEditor, {
    props: { project: { ...project, id: 'p-plain' } },
    global: { plugins: [workspacePinia()] },
  });
  await flushPromises();
  expect(plain.find('[role=alert]').exists()).toBe(false);
  expect(plain.get('ul button').attributes('title')).toBe('plain.txt');
  expect(plain.get('ul button span').classes()).not.toContain('text-[var(--status-success)]');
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

it('DEV-12 shows the file tree scrollbar while scrolling and resizes the pane persistently', async () => {
  const pinia = workspacePinia();
  development.mockImplementation(async (_kind, body) => {
    if (body.action === 'list') return { entries: [{ name: 'a.ts', folder: false }], next_offset: null };
    if (body.action === 'tree_status')
      return { repository: false, revision: '', changes: [], ignored: [], truncated: false };
    throw new Error('unexpected ' + body.action);
  });
  const view = mount(SourceEditor, {
    props: { project },
    global: { plugins: [pinia] },
  });
  await flushPromises();

  const scroller = view.get('.file-tree-scroll');
  expect(scroller.classes()).not.toContain('scrolling');
  await scroller.trigger('scroll');
  expect(scroller.classes()).toContain('scrolling');
  await vi.advanceTimersByTimeAsync(399);
  expect(scroller.classes()).toContain('scrolling');
  await vi.advanceTimersByTimeAsync(1);
  expect(scroller.classes()).not.toContain('scrolling');

  const device = useDevicePreferences();
  const handle = view.get('[data-testid="file-tree-resizer"]');
  expect(handle.attributes('aria-valuenow')).toBe('192');
  await handle.trigger('keydown', { key: 'ArrowRight' });
  expect(handle.attributes('aria-valuenow')).toBe('202');
  expect(device.read(fileTreeWidthKey)).toBe('202');

  const pane = handle.element.parentElement!;
  vi.spyOn(pane, 'getBoundingClientRect').mockReturnValue({
    left: 300,
    top: 0,
    right: 502,
    bottom: 600,
    width: 202,
    height: 600,
    x: 300,
    y: 0,
    toJSON: () => ({}),
  });
  await handle.trigger('pointerdown', { button: 0, clientX: 502 });
  window.dispatchEvent(new MouseEvent('pointermove', { clientX: 560, buttons: 1 }));
  await flushPromises();
  expect(handle.attributes('aria-valuenow')).toBe('260');
  expect(device.read(fileTreeWidthKey)).toBe('202');
  window.dispatchEvent(new MouseEvent('pointerup'));
  expect(device.read(fileTreeWidthKey)).toBe('260');

  await handle.trigger('keydown', { key: 'Home' });
  expect(handle.attributes('aria-valuenow')).toBe('140');
  expect(device.read(fileTreeWidthKey)).toBe('140');
});
