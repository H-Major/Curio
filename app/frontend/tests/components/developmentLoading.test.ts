import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { h, KeepAlive, ref } from 'vue';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { responseError } from '@/api/errors';
import Workbench from '@/components/development/Workbench.vue';
import { provideSourceDrafts } from '@/composables/useSourceDrafts';
import DirectoryPicker from '@/components/development/DirectoryPicker.vue';
import SourceEditor from '@/components/development/SourceEditor.vue';
import GitPanel from '@/components/development/GitPanel.vue';
import RunDetails from '@/components/development/RunDetails.vue';
import RunDetailsStep from '@/components/development/RunDetailsStep.vue';
import { buildGitTreeIndex, resolveGitTreeEntry } from '@/engine/gitPanel';
import {
  buildDiffPreviewLines,
  groupSteps,
} from '@/engine/runDetails';
import { provideRightSidebar } from '@/composables/useRightSidebar';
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

function mountEditor() {
  let drafts!: ReturnType<typeof provideSourceDrafts>;
  const view = mount(
    {
      setup() {
        drafts = provideSourceDrafts(() => [project]);
        return () => h(SourceEditor, { project });
      },
    },
    { global: { plugins: [workspacePinia()] } },
  );
  return { view, drafts };
}

it.each([
  responseError(404),
  responseError(503, { code: 'CODEX_UNREACHABLE' }),
])('DEV-12 recovers collapsed run details after $code without opening', async (failure) => {
  development.mockRejectedValue(failure);
  const view = mount(RunDetails, {
    props: { run: 'demo', status: 'running' },
    global: { plugins: [workspacePinia()] },
  });
  await vi.advanceTimersByTimeAsync(9999);
  expect(view.find('[role="alert"]').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1);
  expect(view.get('[role="alert"]').text()).toContain(failure.message);
  development.mockResolvedValue({ cursor: 1, data: 'recovered', questions: [], done: true });
  await vi.advanceTimersByTimeAsync(5000);
  expect(view.find('[role="alert"]').exists()).toBe(false);
  expect(view.text()).not.toContain('recovered');
  await view.get('button').trigger('click');
  expect(view.get('pre').text()).toBe('recovered');
});

it('DEV-12 hides transient run detail 404s and reports persistent ones after 10 seconds', async () => {
  development.mockRejectedValue(responseError(404));
  const view = mount(RunDetails, {
    props: { run: 'demo' },
    global: { plugins: [workspacePinia()] },
  });
  const toggle = view.get('button');
  await toggle.trigger('click');
  await vi.advanceTimersByTimeAsync(9999);
  expect(view.find('[role="alert"]').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1);
  expect(view.find('[role="alert"]').exists()).toBe(true);

  await toggle.trigger('click');
  development.mockRejectedValueOnce(responseError(404)).mockResolvedValue({
    cursor: 1,
    data: 'recovered',
    questions: [],
    done: true,
  });
  await toggle.trigger('click');
  await flushPromises();
  expect(view.find('[role="alert"]').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(10_000);
  expect(view.text()).toContain('recovered');
  expect(view.find('[role="alert"]').exists()).toBe(false);
});

it('continues a collapsed execution trace after an intermediate gateway timeout', async () => {
  development
    .mockResolvedValueOnce({ cursor: 3, version: 2, data: 'one', questions: [], done: false })
    .mockRejectedValueOnce(responseError(504, { code: 'UPSTREAM_TIMEOUT' }))
    .mockResolvedValueOnce({ cursor: 6, data: 'two', questions: [], done: true });
  const view = mount(RunDetails, {
    props: { run: 'demo', status: 'running' },
    global: { plugins: [workspacePinia()] },
  });
  await vi.advanceTimersByTimeAsync(1200);
  expect(development).toHaveBeenLastCalledWith(
    '/development/runs/demo/events',
    { cursor: 3, wait: true, trace_version: 2 },
    expect.any(AbortSignal),
  );
  expect(development).toHaveBeenCalledTimes(3);
  expect(view.text()).not.toContain('onetwo');
  await view.get('button').trigger('click');
  expect(view.get('pre').text()).toBe('onetwo');
  expect(view.find('[role="alert"]').exists()).toBe(false);
});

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
  const view = mount(RunDetails, { props: { run: 'demo' } });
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
  const { view, drafts } = mountEditor();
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
  expect([...drafts.values()].map((state) => state.draft)).toEqual(['next change']);
  expect(
    development.mock.calls
      .map(([, body]) => body.action)
      .filter((action) => action !== 'tree_status'),
  ).toEqual(['list', 'read', 'save', 'read', 'read']);
});

it('DEV-12 edits Markdown file tasks and source in one draft, saving explicitly with conflict checks', async ({
  onTestFinished,
}) => {
  const markdown = await import('@/engine/markdown');
  const render = markdown.renderMarkdownAsync;
  let highlight!: (html: string) => void;
  const upgrade = vi.spyOn(markdown, 'renderMarkdownAsync').mockImplementationOnce((raw, options) =>
    render(raw, {
      ...options,
      codeHighlighter: () => new Promise<string>((resolve) => { highlight = resolve; }),
    }),
  );
  onTestFinished(() => upgrade.mockRestore());
  const original = '# 工作\r\n\r\n```js\r\n1\r\n```\r\n\r\n- [ ] 同名\r\n  - [ ] 同名\r\n';
  const checked = original.replace('  - [ ]', '  - [x]');
  const writes: { text: string; revision: string }[] = [];
  development.mockImplementation(async (_kind, body) => {
    if (body.action === 'list')
      return { entries: [{ name: 'plan.MD', folder: false }], next_offset: null };
    if (body.action === 'tree_status') return { repository: false };
    if (body.action === 'read')
      return writes.length ? { text: '磁盘内容', revision: 'r3' } : { text: original, revision: 'r1' };
    if (body.action === 'save') {
      writes.push({ text: body.text, revision: body.revision });
      if (writes.length === 2) throw responseError(409, { code: 'SOURCE_CHANGED' });
      return { revision: 'r2' };
    }
    throw new Error('unexpected ' + body.action);
  });
  const { view, drafts } = mountEditor();
  await flushPromises();
  await view.get('button[title="plan.MD"]').trigger('click');
  await flushPromises();
  await vi.dynamicImportSettled();
  expect(view.get('h1').text()).toBe('工作');
  const save = view.get('button[aria-label="保存"]');
  expect(save.attributes('disabled')).toBeDefined();
  const boxes = () => view.findAll<HTMLInputElement>('input[type=checkbox]');
  await boxes()[1].setValue(true);
  expect([...drafts.values()].map((state) => state.draft)).toEqual([checked]);
  highlight('<pre><code><span>1</span></code></pre>');
  await flushPromises();
  expect(view.get('pre code span').text()).toBe('1');
  expect(boxes().map((box) => box.element.checked)).toEqual([false, true]);
  const preview = view.get('[aria-label="Markdown 预览"]').element;
  preview.scrollTop = 100;
  await view.get('[aria-label="返回文件树"]').trigger('click');
  await view.get('[aria-label="返回编辑器"]').trigger('click');
  await view.get('[aria-label="查看源码"]').trigger('click');
  expect(view.get('textarea').element.value).toBe(checked.replaceAll('\r\n', '\n'));
  expect(writes).toHaveLength(0);
  await save.trigger('click');
  await flushPromises();
  expect(writes).toEqual([{ text: checked, revision: 'r1' }]);
  expect(save.attributes('disabled')).toBeDefined();
  const edited = '# 修改\n\n- [X] 已完成';
  await view.get('textarea').setValue(edited);
  await view.get('[aria-label="查看 Markdown 预览"]').trigger('click');
  await flushPromises();
  expect(view.get('[aria-label="Markdown 预览"]').element.scrollTop).toBe(100);
  expect(view.get('h1').text()).toBe('修改');
  expect(boxes()[0].element.checked).toBe(true);
  await boxes()[0].setValue(false);
  await boxes()[0].trigger('keydown', { key: 's', metaKey: true });
  await flushPromises();
  expect(writes[1]).toEqual({ text: edited.replace('[X]', '[ ]'), revision: 'r2' });
  expect(save.attributes('disabled')).toBeDefined();
  expect(view.get('pre').text()).toBe('磁盘内容');
  expect(boxes()[0].element.checked).toBe(false);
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

it('DEV-12 refreshes a cached non-repository after git init in the terminal', async () => {
  const shown = ref(true);
  development.mockRejectedValueOnce(new Error('not a git repository'))
    .mockResolvedValueOnce(mockGitStatus('/work'));
  const view = mount({
    render: () => h(KeepAlive, () => shown.value ? h(GitPanel, { project, dirty: false }) : null),
  });
  await flushPromises();
  expect(development).toHaveBeenCalledTimes(1);
  shown.value = false;
  await flushPromises();
  shown.value = true;
  await flushPromises();
  expect(development).toHaveBeenCalledTimes(2);
  expect(view.get<HTMLSelectElement>('select').element.value).toBe('main');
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

it('WIN-19 uses the server drives and opens a directory below a Windows root', async () => {
  development
    .mockResolvedValueOnce({ ...listing('C:\\Users'), drives: ['C:\\', 'D:\\'] })
    .mockResolvedValueOnce(listing('D:\\', '项目 A'))
    .mockResolvedValueOnce(listing('D:\\项目 A'));
  const view = picker();
  await flushPromises();
  await view
    .findAll('button')
    .find((button) => button.text() === 'D:\\')!
    .trigger('click');
  await flushPromises();
  await view.get('[aria-label="部署机目录"] button').trigger('click');
  await flushPromises();
  expect(development.mock.calls.map(([, body]) => body.path)).toEqual(['', 'D:\\', 'D:\\项目 A']);
});

it.each([
  ['/work', '/work/src'],
  ['D:\\work', 'd:\\work\\src'],
])(
  'DEV-13 merges the current worktree with its branch and preserves distinct upstream and sibling paths (%s)',
  async (root, subdirectory) => {
    const info = mockGitStatus(root);
    info.upstream = 'origin/release/main';
    info.worktrees.push({ path: root + 'er', branch: 'topic', head: info.head, view_id: 'topic', included: false });
    development.mockResolvedValueOnce(info);
    const view = mount(GitPanel, {
      props: {
        project: { ...project, development: { ...project.development!, path: subdirectory } },
        dirty: true,
      },
      global: { plugins: [workspacePinia()] },
    });
    await flushPromises();
    expect(view.text()).toContain('origin/release/main');
    expect(view.findAll('article').map((item) => item.text())).toEqual([
      expect.stringContaining('topic'),
    ]);
    const targets = view.findAll('button').filter((button) => button.text() === '查看');
    expect(targets).toHaveLength(2);
    expect(targets.every((button) => !button.element.disabled)).toBe(true);
    await view.setProps({ dirty: false });
    await targets[0].trigger('click');
    await targets[1].trigger('click');
    expect(view.emitted('worktree')).toEqual([[root], [root + 'er']]);
    await view.get('[aria-label="新建工作树"]').trigger('click');
    expect(view.find('[aria-label="新分支名"]').exists()).toBe(true);
    expect(development).toHaveBeenCalledTimes(1);
  },
);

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

it('DEV-12 groups read steps and builds hunk diffs', () => {
  const steps = [
    { id: '1', kind: 'read', title: 'a.ts', status: 'completed', locations: [], diffs: [], additions: 0, deletions: 0, output: '' },
    { id: '2', kind: 'search', title: 'foo', status: 'completed', locations: [], diffs: [], additions: 0, deletions: 0, output: '' },
    { id: '3', kind: 'edit', title: 'a.ts', status: 'completed', locations: [{ path: 'a.ts' }], diffs: [{ path: 'a.ts', additions: 2, deletions: 1, old_text: '1\n2\n3\n4\n5\n6\n7\n8\n9', new_text: '1\n2\n3\n4\nX\nY\n6\n7\n8\n9' }], additions: 2, deletions: 1, output: '' },
    { id: '4', kind: 'execute', title: 'pnpm test', status: 'in_progress', locations: [], diffs: [], additions: 0, deletions: 0, output: 'line1\nline2\n' },
  ];
  const entries = groupSteps(steps);
  expect(entries).toHaveLength(3);
  expect(entries[0]).toMatchObject({ kind: 'read_group', label: '已探索：读取 1 项 · 搜索 1 次' });
  expect(entries[1]).toMatchObject({ kind: 'step', id: '3' });

  const diffLines = buildDiffPreviewLines(steps[2].diffs[0]);
  expect(diffLines.some((l) => l.kind === 'remove' && l.text === '-5')).toBe(true);
  expect(diffLines.some((l) => l.kind === 'add' && l.text === '+X')).toBe(true);
  expect(diffLines.some((l) => l.kind === 'hunk')).toBe(true);
  expect(diffLines.length).toBeLessThan(12);
});

it.each([false, true])('DEV-12 preserves expanded=%s when a running step fails', async (expanded) => {
  const step = {
    id: 'c1', kind: 'execute', title: 'pnpm test', status: 'in_progress',
    locations: [], diffs: [], additions: 0, deletions: 0, output: 'running tests',
  };
  const view = mount(RunDetailsStep, { props: { step } });
  const toggle = view.get('button[aria-expanded]');
  if (expanded) await toggle.trigger('click');

  await view.setProps({ step: { ...step, status: 'failed', output: 'boom error' } });
  expect(toggle.attributes('aria-expanded')).toBe(String(expanded));
  expect(view.text().includes('boom error')).toBe(expanded);
});

it('DEV-12 keeps active details collapsed by default and supports structured details and expired summaries', async () => {
  const initialSnapshot = {
    meta: { harness: 'Codex', path: '/work', directory: 'work', model: 'gpt-5' },
    summary: {
      harness: 'Codex',
      directory: 'work',
      model: 'gpt-5',
      duration_ms: 100,
      total_steps: 0,
      completed_steps: 0,
      failed_steps: 0,
      running_steps: 0,
      read_count: 0,
      edit_count: 0,
      execute_count: 0,
      other_count: 0,
      additions: 0,
      deletions: 0,
      files: [],
      has_thought: false,
      plan_total: 0,
      plan_completed: 0,
      active_label: null,
    },
    steps: [],
    plan: [],
    thought: '',
    notices: [],
    expired: false,
  };
  const runningSnapshot = {
    ...initialSnapshot,
    summary: {
      ...initialSnapshot.summary,
      duration_ms: 1500,
      total_steps: 3,
      completed_steps: 2,
      running_steps: 1,
      read_count: 2,
      execute_count: 1,
      has_thought: true,
      plan_total: 2,
      plan_completed: 1,
      active_label: '正在运行 pnpm test',
    },
    steps: [
      { id: 'r1', kind: 'read', title: 'src/a.ts', status: 'completed', locations: [{ path: 'src/a.ts' }], diffs: [], additions: 0, deletions: 0, output: 'const a = 1;' },
      { id: 'r2', kind: 'search', title: 'searchTerm', status: 'completed', locations: [], diffs: [], additions: 0, deletions: 0, output: '1 match' },
      { id: 'c1', kind: 'execute', title: 'pnpm test', command: 'pnpm test', status: 'in_progress', locations: [], diffs: [], additions: 0, deletions: 0, output: 'running tests\n' },
    ],
    plan: [
      { content: 'Inspect files', status: 'completed' },
      { content: 'Run tests', status: 'in_progress' },
    ],
    thought: 'Need to check race condition first.',
  };
  const finishedSnapshot = {
    ...runningSnapshot,
    summary: {
      ...runningSnapshot.summary,
      duration_ms: 4200,
      total_steps: 4,
      completed_steps: 3,
      failed_steps: 1,
      running_steps: 0,
      edit_count: 1,
      additions: 3,
      deletions: 1,
      files: [{ path: 'src/a.ts', additions: 3, deletions: 1 }],
      active_label: null,
    },
    steps: [
      runningSnapshot.steps[0],
      runningSnapshot.steps[1],
      {
        id: 'e1',
        kind: 'edit',
        title: 'src/a.ts',
        status: 'completed',
        locations: [{ path: 'src/a.ts' }],
        diffs: [{ path: 'src/a.ts', additions: 3, deletions: 1, old_text: 'old\n', new_text: 'new1\nnew2\nnew3\n' }],
        additions: 3,
        deletions: 1,
        output: '',
      },
      {
        id: 'c1',
        kind: 'execute',
        title: 'pnpm test',
        command: 'pnpm test',
        status: 'failed',
        exit_code: 7,
        locations: [],
        diffs: [],
        additions: 0,
        deletions: 0,
        output: 'boom error\n',
        duration_ms: 1200,
      },
    ],
  };

  let receiveSteps!: (page: unknown) => void;
  let finishRun!: (page: unknown) => void;
  development
    .mockResolvedValueOnce({
      data: '',
      cursor: 0,
      done: false,
      lost: false,
      version: 1,
      snapshot: initialSnapshot,
      questions: [],
    })
    .mockImplementationOnce(() => new Promise((resolve) => {
      receiveSteps = resolve;
    }))
    .mockImplementation(() => new Promise((resolve) => {
      finishRun = resolve;
    }));

  const view = mount(RunDetails, { props: { run: 'structured-1', status: 'queued' } });
  const heading = () => view.get('[data-testid="run-details-heading"]');
  const activity = () => view.find('[data-testid="run-details-activity"]');
  const terminalIcon = () => heading().get('svg');
  expect(heading().text()).toBe('执行详情');
  expect(activity().exists()).toBe(false);
  expect(terminalIcon().classes()).not.toContain('curio-status-pulse');
  await view.setProps({ status: 'running' });
  await flushPromises();
  expect(terminalIcon().classes()).toContain('curio-status-pulse');
  expect(heading().text()).toBe('执行详情');
  expect(activity().exists()).toBe(false);

  receiveSteps({
    data: '',
    cursor: 0,
    done: false,
    lost: false,
    version: 2,
    snapshot: runningSnapshot,
    questions: [
      {
        id: 'q1',
        title: '允许执行命令',
        command: 'pnpm test',
        detail: '{"cwd":"/work"}',
        warning: '选择始终允许后，Harness 可能记住该授权。',
        text: false,
        options: [
          { id: 'allow', label: '允许', kind: 'allow_once' },
          { id: 'deny', label: '拒绝', kind: 'reject_once' },
        ],
      },
    ],
  });
  await flushPromises();
  const activityLine = activity().element;

  expect(view.get('button').attributes('aria-expanded')).toBe('false');
  expect(view.text()).not.toContain('src/a.ts');
  expect(view.text()).not.toContain('running tests');
  expect(heading().text()).toMatch(/执行详情\s*· 3 步 · 1.5s/);
  expect(activity().text()).toBe('正在运行 pnpm test');
  expect(view.get('[data-testid="run-details-question"]').text()).toContain('pnpm test');
  expect(view.get('[data-testid="run-details-question"]').text()).toContain('选择始终允许');

  await activity().trigger('click');
  const runningPanel = view.get('[data-testid="run-details-panel"]');
  expect(activity().element).toBe(activityLine);
  await runningPanel.get('[title="pnpm test"]').trigger('click');
  expect(runningPanel.text()).toContain('running tests');
  await view.get('button').trigger('click');
  expect(view.find('[data-testid="run-details-panel"]').exists()).toBe(false);
  expect(view.text()).not.toContain('running tests');

  finishRun({
    data: '',
    cursor: 0,
    done: true,
    lost: false,
    version: 5,
    snapshot: finishedSnapshot,
    questions: [],
  });
  await flushPromises();
  await view.setProps({ status: 'completed' });
  await flushPromises();
  expect(terminalIcon().classes()).not.toContain('curio-status-pulse');
  expect(view.find('[data-testid="run-details-panel"]').exists()).toBe(false);
  expect(heading().text()).toMatch(/执行详情\s*· 4 步 · 4.2s/);
  expect(activity().element).toBe(activityLine);
  expect(activity().text()).toBe('命令 pnpm test');
  expect(view.get('[data-testid="changed-files"]').text()).toContain('src/a.ts');

  // Failed commands show their exit code but keep output collapsed until clicked.
  await view.get('button').trigger('click');
  await flushPromises();
  expect(view.get('[data-testid="run-details-plan"]').text()).toContain('Inspect files');
  const thought = view.get('[data-testid="run-details-thought"]');
  expect(thought.text()).not.toContain('Need to check race condition first.');
  await thought.get('button').trigger('click');
  expect(thought.text()).toContain('Need to check race condition first.');
  expect(view.get('[data-testid="run-details-read-group"]').text()).toContain('已探索：读取 1 项 · 搜索 1 次');
  expect(view.text()).toContain('退出 7');
  expect(view.text()).not.toContain('boom error');
  const command = view.get('[title="pnpm test"]');
  await command.trigger('click');
  expect(view.text()).toContain('boom error');
  await command.trigger('click');
  expect(view.text()).not.toContain('boom error');
  expect(view.get('[data-testid="run-details-panel"]').find('[data-testid="changed-files"]').exists()).toBe(false);

  // Expired historical snapshot renders structured summary instead of raw log
  development.mockReset();
  development.mockResolvedValueOnce({
    data: '/work · gpt-5',
    cursor: 13,
    done: true,
    lost: false,
    version: 1,
    questions: [],
    snapshot: {
      meta: { harness: 'OpenCode', path: '/work', directory: 'work', model: 'gpt-5', duration_ms: 3100 },
      summary: {
        harness: 'OpenCode',
        directory: 'work',
        model: 'gpt-5',
        duration_ms: 3100,
        total_steps: 3,
        completed_steps: 3,
        failed_steps: 0,
        running_steps: 0,
        read_count: 1,
        edit_count: 1,
        execute_count: 1,
        other_count: 0,
        additions: 5,
        deletions: 2,
        files: [{ path: 'src/main.ts', additions: 5, deletions: 2 }],
        has_thought: false,
        plan_total: 0,
        plan_completed: 0,
      },
      steps: [],
      plan: [],
      thought: '',
      notices: [],
      expired: true,
    },
  });
  const expiredView = mount(RunDetails, { props: { run: 'old-1' } });
  expect(development).not.toHaveBeenCalled();
  const historicalActivity = () => expiredView.find('[data-testid="run-details-activity"]');
  expect(historicalActivity().exists()).toBe(false);
  await expiredView.get('button').trigger('click');
  await flushPromises();
  expect(expiredView.get('[data-testid="run-details-heading"]').text()).toMatch(/执行详情\s*· 3 步 · 3.1s/);
  expect(historicalActivity().text()).toBe('已保留执行摘要');
  expect(expiredView.text()).toContain('详细命令输出已过期');
  expect(expiredView.get('[data-testid="changed-files"]').text()).toContain('src/main.ts');
});

it('DEV-12 expands the historical changed files independently and opens a file in the right sidebar', async () => {
  const pinia = workspacePinia();
  const { useProjectStore } = await import('@/stores/project');
  const { ref } = await import('vue');
  const projectStore = useProjectStore(pinia);
  projectStore.projects = [project];
  projectStore.currentId = project.id;

  const files = ['src/a.ts', 'src/b.ts', 'src/c.ts', 'src/main.ts'].map((path) => ({
    path, additions: 1, deletions: 0,
  }));

  let sidebarRef!: ReturnType<typeof provideRightSidebar>;
  const Wrapper = {
    components: { RunDetails },
    setup() {
      sidebarRef = provideRightSidebar(ref(false));
      return { files };
    },
    template: '<RunDetails run="jump-1" :saved-files="files" />',
  };
  const view = mount(Wrapper, { global: { plugins: [pinia] } });
  const changed = view.get('[data-testid="changed-files"]');
  const toggle = changed.get('[aria-expanded="false"]');
  expect(changed.findAll('li')).toHaveLength(3);
  await toggle.trigger('click');
  expect(toggle.attributes('aria-expanded')).toBe('true');
  expect(changed.findAll('li')).toHaveLength(4);
  expect(view.find('[data-testid="run-details-panel"]').exists()).toBe(false);
  expect(development).not.toHaveBeenCalled();
  await changed.get('[title="src/main.ts"]').trigger('click');
  expect(sidebarRef.active.value).toBe('files');
  expect(sidebarRef.pendingFile.value?.path).toBe('src/main.ts');
  await toggle.trigger('click');
  expect(changed.findAll('li')).toHaveLength(3);
});

it('AC-52 follows external worktrees, keeps drafts separate and falls back only for viewing', async () => {
  const { ref } = await import('vue');
  const { useProjectStore } = await import('@/stores/project');
  const pinia = workspacePinia();
  const store = useProjectStore(pinia);
  store.projects = [project];
  store.currentId = project.id;
  const a = { path: '/work', branch: 'main', view_id: 'a', head: 'abc' };
  const b = { path: '/other', branch: 'topic', view_id: 'b', head: 'def' };
  let views = [a];
  development.mockImplementation(async (_url, body) => {
    if (body.action === 'worktrees') return { views };
    if (body.action === 'list') return { entries: [{ name: 'same.py', folder: false }] };
    if (body.action === 'tree_status') return { repository: false };
    if (body.action === 'read') return { text: body.view_id ?? 'base', revision: '1' };
    throw new Error('unexpected ' + body.action);
  });
  let sidebar!: ReturnType<typeof provideRightSidebar>;
  const wrapper = mount({
    components: { Workbench, RunDetails },
    setup() {
      sidebar = provideRightSidebar(ref(false));
      provideSourceDrafts(() => [project]);
      const files = [{ path: '/other/same.py', additions: 1, deletions: 0 }];
      return { project, files };
    },
    template: '<Workbench :project="project" active="files" /><RunDetails run="r" :saved-files="files" />',
  }, { global: { plugins: [pinia] } });
  await flushPromises();
  views = [a, b];
  sidebar.worktrees.schedule(0);
  await vi.advanceTimersByTimeAsync(1);
  await flushPromises();
  await wrapper.get('select[aria-label="查看工作树"]').setValue('/other');
  await flushPromises();
  await wrapper.get('ul button').trigger('click');
  await flushPromises();
  expect(wrapper.get('textarea').element.value).toBe('b');
  await wrapper.get('textarea').setValue('unsaved in B');
  sidebar.openFile('same.py');
  await flushPromises();
  expect(wrapper.get('textarea').element.value).toBe('base');
  await wrapper.get('[title="/other/same.py"]').trigger('click');
  await flushPromises();
  expect(wrapper.get('textarea').element.value).toBe('unsaved in B');
  views = [a];
  window.dispatchEvent(new Event('focus'));
  await flushPromises();
  expect(sidebar.worktrees.viewing.value?.development?.path).toBe('/work');
  expect(wrapper.get('textarea[readonly]').element).toHaveProperty('value', 'unsaved in B');
  expect(wrapper.get('[title="/other/same.py"]').attributes('disabled')).toBeDefined();
  expect(store.current?.development).toEqual(project.development);
  expect(development.mock.calls.every(([url]) => url === '/development/files')).toBe(true);
});
