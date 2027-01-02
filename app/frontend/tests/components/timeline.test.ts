import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { workspacePinia } from '../workspaceAccount';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useSettingsStore } from '@/stores/settings';
import { useTimelineStore } from '@/stores/timeline';
import { applyBatch, blocks } from '@/engine/timeline';
import type { Batch, Head, Snapshot, Item, ToolBody } from '@/types/timeline';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import TimelineBlock from '@/components/development/TimelineBlock.vue';
import TimelineImage from '@/components/development/TimelineImage.vue';

let mock: MockCurioServer;
enableAutoUnmount(afterEach);
beforeEach(async () => {
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  await useSettingsStore().init();
});
afterEach(() => {
  setTransportForTest(null);
  vi.restoreAllMocks();
});

const head: Head = {
  branch_id: 'b-root',
  request_id: 'req',
  run_id: 'run',
  parent_execution_id: null,
  purpose: 'answer',
  harness_id: 'external',
  run_seq: 5,
  status: 'running',
  visible_status: 'running',
  phase: 'active',
  started_at: new Date().toISOString(),
  finished_at: null,
  duration_ms: 1400,
  ticking: true,
  reason_code: null,
  completed_version_id: null,
  required_count: 0,
  background_count: 0,
};
const ended: Head = {
  ...head,
  run_seq: 7,
  status: 'completed',
  visible_status: 'completed',
  phase: 'ended',
  finished_at: new Date().toISOString(),
  ticking: false,
  completed_version_id: 'v',
};
const key = (position: number, revision = 1) => ({
  item_id: 'item' + position,
  position,
  revision,
  agent_id: null,
  parent_item_id: null,
});
const tool: ToolBody = {
  kind: 'read',
  state: 'in_progress',
  label: '检查页面',
  duration_ms: null,
  exit_code: null,
  detail_revision: 1,
  truncated: false,
};
const before: Snapshot = {
  execution_id: 'run',
  epoch: 'one',
  cursor: 8,
  head,
  mode: 'snapshot',
  before: null,
  items: [
    {
      ...key(1),
      kind: 'text',
      body: { channel: 'assistant', text: '甲🔥', closed: true },
      range: { start_cp: 0, end_cp: 2 },
    },
    { ...key(2), kind: 'tool', body: tool },
  ],
};
const ninth: Batch = {
  type: 'timeline.batch',
  v: 1,
  execution_id: 'run',
  epoch: 'one',
  from_cursor: 8,
  to_cursor: 9,
  committed_at: new Date().toISOString(),
  head,
  changes: [
    { ...key(2, 2), type: 'tool.finished', body: { ...tool, state: 'completed', duration_ms: 42 } },
    { ...key(3), type: 'text.delta', body: { channel: 'assistant', append: '\n\n乙' } },
  ],
};
const last: Batch = {
  ...ninth,
  head: ended,
  from_cursor: 9,
  to_cursor: 10,
  changes: [
    {
      ...key(3, 2),
      type: 'text.closed',
      body: { channel: 'assistant', text: '\n\n乙', closed: true },
    },
    { type: 'turn.finished' },
  ],
};

it('applies 8,10,10,9 atomically and drops old epochs', () => {
  const store = useTimelineStore();
  store.hydrate([before], [before]);
  store.ingest(last);
  store.ingest(last);
  expect(store.views.run.cursor).toBe(8);
  store.ingest(ninth);
  store.ingest(last);
  const result = store.views.run;
  expect(result.cursor).toBe(10);
  expect(result.items[2]).toMatchObject({ range: { start_cp: 2, end_cp: 5 } });
  expect(result.items[1]).toMatchObject({ position: 2, revision: 2, body: { state: 'completed' } });
  expect(result.head.ticking).toBe(false);
  const restored = { ...before, epoch: 'restored' };
  store.hydrate([restored], [restored]);
  store.ingest(ninth);
  expect(store.views.run.cursor).toBe(8);
  expect(() =>
    applyBatch(before, { ...ninth, changes: [ninth.changes[0], ninth.changes[0]] }),
  ).toThrow();
  expect(before.items[1].revision).toBe(1);
  expect(() => applyBatch(before, { ...ninth, to_cursor: Number.MAX_SAFE_INTEGER + 1 })).toThrow();
});

it('groups mixed tools including failures without crossing images, text or agent boundaries', () => {
  const items: Item[] = [
    ...before.items,
    { ...key(3), kind: 'tool', body: { ...tool, kind: 'search' } },
    {
      ...key(4),
      kind: 'image',
      body: {
        media_id: 'png',
        origin: 'tool',
        slot: 0,
        state: 'missing',
        height: null,
        width: null,
        bytes: null,
        mime: null,
        has_thumbnail: false,
      },
    },
    { ...key(5), kind: 'tool', body: { ...tool, kind: 'execute', state: 'failed' } },
    { ...key(6), kind: 'tool', body: { ...tool, kind: 'edit' } },
    {
      ...key(7),
      kind: 'text',
      body: { channel: 'assistant', text: '乙', closed: true },
      range: null,
    },
    { ...key(8), kind: 'tool', body: tool },
    { ...key(9), kind: 'tool', agent_id: 'child', body: tool },
  ];
  const rows = blocks({ ...before, items });
  expect(rows.map((r) => r.items.length)).toEqual([2, 1, 2, 1, 1]);
  expect(rows.map((r) => r.answer_offset)).toEqual([2, 2, 2, 3, 3]);
  const view = mount(TimelineBlock, { props: { run: 'run', items: rows[1].items, ended: true } });
  expect(view.text()).toContain('图片无法预览');
});

it('previews one active tool and preserves expansion as parallel steps arrive and finish', async () => {
  useTimelineStore().hydrate([before], [before]);
  const first: Item = { ...key(2), kind: 'tool', body: { ...tool, start_ms: 200 } };
  const command: Item = {
    ...key(3),
    kind: 'tool',
    body: { ...tool, kind: 'execute', label: '运行命令', start_ms: 400 },
  };
  const view = mount(TimelineBlock, { props: { run: 'run', items: [first], ended: false } });
  const button = view.get('button');
  expect(button.attributes('aria-expanded')).toBe('false');
  expect(button.text()).toContain('执行中');
  expect(button.text()).toContain('检查页面');
  expect(button.text()).toContain('1 步');
  expect(button.text()).not.toContain('1.2s');
  await view.setProps({ items: [first, command] });
  expect(button.text()).toContain('运行命令');
  expect(button.text()).not.toContain('检查页面');
  await button.trigger('click');
  expect(button.text()).not.toContain('运行命令');
  const items: Item[] = [
    { ...first, body: { ...first.body, state: 'completed', end_ms: 1800, duration_ms: 1600 } },
    {
      ...command,
      body: { ...command.body, state: 'failed', exit_code: 1, end_ms: 1100, duration_ms: 700 },
    },
    {
      ...key(4),
      kind: 'tool',
      body: {
        ...tool,
        kind: 'search',
        state: 'completed',
        start_ms: 1200,
        end_ms: 1500,
        duration_ms: 300,
      },
    },
  ];
  await view.setProps({ items, ended: true });
  expect(button.attributes('aria-expanded')).toBe('true');
  expect(view.text()).toContain('退出 1');
  expect(button.text()).toContain('执行步骤');
  expect(button.text()).toContain('3 步');
  expect(button.text()).not.toContain('1.6s');
  await button.trigger('click');
  expect(view.text()).not.toMatch(/失败|退出|运行命令/);
});

it('renders a step between two selectable paragraphs and loads details only on expansion', async () => {
  const store = useTimelineStore();
  const snap = applyBatch(applyBatch(before, ninth), last);
  store.hydrate([snap], [snap]);
  const read = vi
    .fn()
    .mockResolvedValue({ revision: 1, text: 'command output', next: null, diffs: [] });
  mock.api.execution = read;
  const version = (await mock.api.getBranch('b-root')).turns[0].answer_versions[0];
  const wrapper = mount(MessageBubble, {
    props: {
      branchId: 'b-root',
      questionMessageId: 'q',
      questionText: 'Q',
      questionCreatedAt: '',
      version: { ...version, run_id: 'run', status: 'completed', raw_text: '甲🔥\n\n乙' },
    },
  });
  await vi.waitFor(() => expect(wrapper.find('[data-timeline-block]').exists()).toBe(true));
  const text = wrapper.get('[data-testid="answer-bubble"]').text();
  expect(wrapper.findAll('[data-execution-status-row]')).toHaveLength(1);
  expect(text.indexOf('已完成')).toBeGreaterThan(text.indexOf('甲🔥'));
  expect(text.indexOf('乙')).toBeGreaterThan(text.indexOf('已完成'));
  expect(text).not.toContain('检查页面');
  const group = wrapper.get('[data-timeline-block]');
  expect(group.text()).toContain('1 步');
  expect(group.text()).toContain('1.4s');
  expect(group.text()).not.toContain('42ms');
  await group.get('button').trigger('click');
  expect(group.text()).toContain('检查页面');
  expect(group.text()).toContain('42ms');
  expect(read).not.toHaveBeenCalled();
  await group.findAll('button')[1].trigger('click');
  await flushPromises();
  expect(wrapper.text()).toContain('command output');
  expect(
    wrapper
      .findAll('.curio-prose')
      .map((v) => v.text())
      .join(''),
  ).toBe('甲🔥乙');
});

it('US-01/US-06 fuses single tool block running, post-tool thinking, and completion without accent color', async () => {
  const store = useTimelineStore();
  const runningSnap: Snapshot = {
    ...before,
    head: { ...head, duration_ms: 27000 },
    items: [
      { ...key(1), kind: 'tool', body: { ...tool, label: '读取 MessageBubble.vue', start_ms: 1000 } },
    ],
  };
  store.hydrate([runningSnap], [runningSnap]);
  const version = (await mock.api.getBranch('b-root')).turns[0].answer_versions[0];
  const activeRun = {
    run_id: 'run',
    branch_id: 'b-root',
    message_id: 'q',
    answer_version_id: version.id,
    status: 'running' as const,
    visible_status: 'running' as const,
    seq: 5,
    text: '',
    error: null,
    pending_approval: null,
    completed_version_id: null,
    model: 'gpt-6-luna',
    effort: 'medium',
    updated_at: new Date().toISOString(),
  };
  const wrapper = mount(MessageBubble, {
    props: {
      branchId: 'b-root',
      questionMessageId: 'q',
      questionText: 'Q',
      questionCreatedAt: '',
      version: { ...version, run_id: 'run', status: 'running', raw_text: '' },
      activeRun,
    },
  });
  await vi.waitFor(() => expect(wrapper.find('[data-timeline-block]').exists()).toBe(true));
  expect(wrapper.findAll('[data-execution-status-row]')).toHaveLength(1);
  expect(wrapper.find('[data-bottom-status-row]').exists()).toBe(false);
  const row = wrapper.get('[data-execution-status-row]');
  expect(row.html()).not.toContain('--accent-primary');
  expect(row.get('button').text()).toContain('执行中');
  expect(row.get('button').text()).toContain('1 步');
  expect(row.get('button').text()).toContain('27s');
  const preview = row.get('[data-status-preview]');
  expect(preview.text()).toBe('读取 MessageBubble.vue');
  expect(preview.classes()).toContain('truncate');
  expect(preview.classes()).toContain('pl-5');

  // Expand, then finish tool while still streaming prose: preserve expansion and switch phase to thinking
  await row.get('button').trigger('click');
  expect(row.find('[data-status-preview]').exists()).toBe(false);
  const postToolSnap: Snapshot = {
    ...runningSnap,
    cursor: 9,
    items: [
      {
        ...key(1, 2),
        kind: 'tool',
        body: { ...tool, state: 'completed', duration_ms: 4000, start_ms: 1000, end_ms: 5000 },
      },
    ],
  };
  store.hydrate([postToolSnap], [postToolSnap]);
  await flushPromises();
  expect(wrapper.findAll('[data-execution-status-row]')).toHaveLength(1);
  expect(wrapper.get('[data-timeline-block] button').attributes('aria-expanded')).toBe('true');
  expect(wrapper.get('[data-timeline-block] button').text()).toContain('正在思考');
  expect(wrapper.get('[data-timeline-block] button').text()).toContain('27s');
  expect(wrapper.get('[data-timeline-block] button').text()).not.toContain('4.0s');

  const arrow = row.get('button .wave-part svg').element;
  await row.get('button').trigger('click');
  expect(row.get('button').attributes('aria-expanded')).toBe('false');
  expect(row.get('button .wave-part svg').element).toBe(arrow);
  await row.get('button').trigger('click');
  expect(row.get('button .wave-part svg').element).toBe(arrow);

  // Complete turn: weakens to 已完成 and still only 1 row
  store.hydrate([{ ...postToolSnap, head: { ...ended, duration_ms: 27000 } }], [
    { ...postToolSnap, head: { ...ended, duration_ms: 27000 } },
  ]);
  await wrapper.setProps({
    activeRun: null,
    version: { ...version, run_id: 'run', status: 'completed', raw_text: '完成正文' },
  });
  await flushPromises();
  expect(wrapper.findAll('[data-execution-status-row]')).toHaveLength(1);
  expect(wrapper.get('[data-timeline-block] button').attributes('aria-expanded')).toBe('true');
  expect(wrapper.get('[data-timeline-block] button').text()).toContain('已完成');
  expect(wrapper.get('[data-timeline-block] button').text()).toContain('1 步');
  expect(wrapper.get('[data-timeline-block] button').text()).toContain('27s');
});

it('US-02 handles multi-block light headers, active tail drop, trailing prose, and final summary', async () => {
  const store = useTimelineStore();
  const multiActive: Snapshot = {
    execution_id: 'run-multi',
    epoch: 'e1',
    cursor: 5,
    head: { ...head, run_id: 'run-multi', duration_ms: 27000 },
    mode: 'snapshot',
    before: null,
    items: [
      { ...key(1), kind: 'tool', body: { ...tool, state: 'completed', label: '第一步', duration_ms: 5000 } },
      { ...key(2), kind: 'tool', body: { ...tool, state: 'completed', label: '第二步', duration_ms: 3000 } },
      {
        ...key(3),
        kind: 'text',
        body: { channel: 'assistant', text: '中间正文', closed: true },
        range: { start_cp: 0, end_cp: 4 },
      },
      { ...key(4), kind: 'tool', body: { ...tool, state: 'in_progress', label: '运行前端定向测试' } },
    ],
  };
  store.hydrate([multiActive], [multiActive]);
  const version = (await mock.api.getBranch('b-root')).turns[0].answer_versions[0];
  const activeRun = {
    run_id: 'run-multi',
    branch_id: 'b-root',
    message_id: 'q',
    answer_version_id: version.id,
    status: 'running' as const,
    visible_status: 'running' as const,
    seq: 5,
    text: '中间正文',
    error: null,
    pending_approval: null,
    completed_version_id: null,
    model: 'gpt-6-luna',
    effort: 'medium',
    updated_at: new Date().toISOString(),
  };
  const wrapper = mount(MessageBubble, {
    props: {
      branchId: 'b-root',
      questionMessageId: 'q',
      questionText: 'Q',
      questionCreatedAt: '',
      version: { ...version, run_id: 'run-multi', status: 'running', raw_text: '中间正文' },
      activeRun,
    },
  });
  await vi.waitFor(() => expect(wrapper.findAll('[data-timeline-block]')).toHaveLength(2));
  const blockRows = () => wrapper.findAll('[data-timeline-block]');
  // Preceding block: light collapse bar, step count only, NO duration
  expect(blockRows()[0].get('button').text()).toContain('执行步骤');
  expect(blockRows()[0].get('button').text()).toContain('2 步');
  expect(blockRows()[0].get('button').text()).not.toContain('27s');
  expect(blockRows()[0].get('button').text()).not.toContain('5.0s');
  // Active tail block: 执行中 + 本段步数 + 整轮耗时 + 预览; no bottom row
  expect(blockRows()[1].get('button').text()).toContain('执行中');
  expect(blockRows()[1].get('button').text()).toContain('1 步');
  expect(blockRows()[1].get('button').text()).toContain('27s');
  expect(blockRows()[1].get('[data-status-preview]').text()).toBe('运行前端定向测试');
  expect(wrapper.find('[data-bottom-status-row]').exists()).toBe(false);

  // User expands block 1; then trailing prose starts streaming -> active status moves to bottom row
  await blockRows()[0].get('button').trigger('click');
  const multiTrailingProse: Snapshot = {
    ...multiActive,
    cursor: 6,
    items: [
      multiActive.items[0],
      multiActive.items[1],
      multiActive.items[2],
      { ...key(4, 2), kind: 'tool', body: { ...tool, state: 'completed', label: '运行前端定向测试', duration_ms: 2000 } },
      {
        ...key(5),
        kind: 'text',
        body: { channel: 'assistant', text: '末尾正文', closed: false },
        range: { start_cp: 4, end_cp: 8 },
      },
    ],
  };
  store.hydrate([multiTrailingProse], [multiTrailingProse]);
  await wrapper.setProps({ activeRun: { ...activeRun, text: '中间正文末尾正文' } });
  await flushPromises();
  expect(blockRows()[0].get('button').attributes('aria-expanded')).toBe('true');
  expect(blockRows()[1].get('button').text()).toContain('执行步骤');
  expect(blockRows()[1].get('button').text()).not.toContain('27s');
  const bottom = wrapper.get('[data-bottom-status-row]');
  expect(bottom.text()).toContain('正在思考');
  expect(bottom.text()).toContain('3 步');
  expect(bottom.text()).toContain('27s');
  expect(bottom.find('button').exists()).toBe(false);

  // Completion: both blocks remain light bars, bottom shows 已完成 · 3 步 · 27s
  store.hydrate([{ ...multiTrailingProse, head: { ...ended, run_id: 'run-multi', duration_ms: 27000 } }], [
    { ...multiTrailingProse, head: { ...ended, run_id: 'run-multi', duration_ms: 27000 } },
  ]);
  await wrapper.setProps({
    activeRun: null,
    version: { ...version, run_id: 'run-multi', status: 'completed', raw_text: '中间正文末尾正文' },
  });
  await flushPromises();
  expect(blockRows()[0].get('button').attributes('aria-expanded')).toBe('true');
  expect(wrapper.get('[data-bottom-status-row]').text()).toContain('已完成');
  expect(wrapper.get('[data-bottom-status-row]').text()).toContain('3 步');
  expect(wrapper.get('[data-bottom-status-row]').text()).toContain('27s');
});

it('US-04/US-05 places retry outside single-block collapse, appends background count, and renders legacy summary', async () => {
  const store = useTimelineStore();
  const failedSnap: Snapshot = {
    execution_id: 'run-fail',
    epoch: 'e1',
    cursor: 3,
    head: {
      ...ended,
      run_id: 'run-fail',
      status: 'failed',
      visible_status: 'failed',
      completed_version_id: null,
      duration_ms: 19000,
      background_count: 1,
    },
    mode: 'snapshot',
    before: null,
    items: [
      { ...key(1), kind: 'tool', body: { ...tool, state: 'failed', label: '构建失败', exit_code: 1 } },
    ],
  };
  store.hydrate([failedSnap], [failedSnap]);
  const version = (await mock.api.getBranch('b-root')).turns[0].answer_versions[0];
  const wrapper = mount(MessageBubble, {
    props: {
      branchId: 'b-root',
      questionMessageId: 'q',
      questionText: 'Q',
      questionCreatedAt: '',
      isLastTurn: true,
      version: {
        ...version,
        run_id: 'run-fail',
        status: 'failed',
        raw_text: '',
        error: { code: 'DEVELOPMENT_EXITED', message: '命令退出码 1', retryable: true },
      },
    },
  });
  await vi.waitFor(() => expect(wrapper.find('[data-timeline-block]').exists()).toBe(true));
  expect(wrapper.findAll('[data-execution-status-row]')).toHaveLength(1);
  const toggleBtn = wrapper.get('[data-timeline-block] button[aria-expanded]');
  expect(toggleBtn.attributes('aria-expanded')).toBe('false');
  expect(toggleBtn.text()).toContain('生成失败');
  expect(toggleBtn.text()).toContain('1 步');
  expect(toggleBtn.text()).toContain('19s');
  expect(toggleBtn.text()).toContain('后台运行 1 项');
  expect(toggleBtn.html()).toContain('min-h-8');
  expect(wrapper.get('[data-execution-status-row]').classes()).toContain('flex-wrap');
  const retryBtn = wrapper.findAll('button').find((b) => b.text().includes('重新发送'))!;
  expect(toggleBtn.element.contains(retryBtn.element)).toBe(false);
  await retryBtn.trigger('click');
  expect(wrapper.emitted('retry')).toEqual([['run-fail']]);
  expect(toggleBtn.attributes('aria-expanded')).toBe('false');
  expect(wrapper.text()).toContain('命令退出码 1');

  // Pure chat completed with background service shows tail summary with background count
  const pureBgSnap: Snapshot = {
    execution_id: 'run-bg',
    epoch: 'e1',
    cursor: 2,
    head: { ...ended, run_id: 'run-bg', duration_ms: 27000, background_count: 1 },
    mode: 'snapshot',
    before: null,
    items: [],
  };
  store.hydrate([pureBgSnap], [pureBgSnap]);
  const pureBg = mount(MessageBubble, {
    props: {
      branchId: 'b-root',
      questionMessageId: 'q-bg',
      questionText: 'Q-bg',
      questionCreatedAt: '',
      version: { ...version, run_id: 'run-bg', status: 'completed', raw_text: '后台已启动' },
    },
  });
  await flushPromises();
  const pureBgRow = pureBg.get('[data-bottom-status-row]');
  expect(pureBgRow.text()).toContain('已完成');
  expect(pureBgRow.text()).toContain('27s');
  expect(pureBgRow.text()).toContain('后台运行 1 项');
  expect(pureBgRow.find('button').exists()).toBe(false);

  // Legacy execution_summary without timeline: read-only row without expand arrow
  const legacy = mount(MessageBubble, {
    props: {
      branchId: 'b-root',
      questionMessageId: 'q2',
      questionText: 'Q2',
      questionCreatedAt: '',
      version: {
        ...version,
        run_id: 'legacy-run',
        status: 'completed',
        raw_text: '旧回答',
        execution_summary: { total_steps: 9, duration_ms: 27000 },
      },
    },
  });
  await flushPromises();
  const legacyRow = legacy.get('[data-bottom-status-row]');
  expect(legacyRow.text()).toContain('执行摘要');
  expect(legacyRow.text()).toContain('9 步');
  expect(legacyRow.text()).toContain('27s');
  expect(legacyRow.find('button').exists()).toBe(false);
});

it.each(['png', 'gif'] as const)('recovers an inline %s preview after reconnect', async (ext) => {
  const mime = `image/${ext}` as const;
  vi.useFakeTimers();
  const read = vi
    .fn()
    .mockRejectedValueOnce(new DOMException('Interrupted', 'AbortError'))
    .mockResolvedValueOnce(new Blob(['picture'], { type: mime }));
  vi.stubGlobal(
    'URL',
    class extends URL {
      static createObjectURL = vi.fn().mockReturnValue('blob:preview');
      static revokeObjectURL = vi.fn();
    },
  );
  mock.api.executionMedia = read;
  const wrapper = mount(TimelineImage, {
    props: {
      run: 'run',
      image: {
        media_id: 'preview',
        origin: 'tool',
        slot: 0,
        state: 'available',
        mime,
        width: 30,
        height: 30,
        bytes: 7,
        has_thumbnail: ext !== 'gif',
      },
    },
  });
  try {
    await flushPromises();
    expect(read).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(400);
    expect(read).toHaveBeenCalledTimes(2);
    expect(read).toHaveBeenLastCalledWith(
      'run', 'preview', ext === 'gif' ? 'original' : 'thumb', expect.anything(),
    );
    expect(wrapper.get('img').attributes('src')).toBe('blob:preview');
  } finally {
    wrapper.unmount();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  }
});
