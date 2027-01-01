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
  expect(button.text()).toContain('检查页面');
  expect(button.text()).toContain('1.2s');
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
  expect(button.text()).toContain('3 步');
  expect(button.text()).toContain('1.6s');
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
  expect(text.indexOf('执行详情')).toBeGreaterThan(text.indexOf('甲🔥'));
  expect(text.indexOf('乙')).toBeGreaterThan(text.indexOf('执行详情'));
  expect(text).not.toContain('检查页面');
  const group = wrapper.get('[data-timeline-block]');
  expect(group.text()).toContain('42ms');
  await group.get('button').trigger('click');
  expect(group.text()).toContain('检查页面');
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

it('recovers a process thumbnail when the first read is interrupted during reconnect', async () => {
  vi.useFakeTimers();
  const read = vi
    .fn()
    .mockRejectedValueOnce(new DOMException('Interrupted', 'AbortError'))
    .mockResolvedValueOnce(new Blob(['picture'], { type: 'image/png' }));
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
        mime: 'image/png',
        width: 30,
        height: 30,
        bytes: 7,
        has_thumbnail: true,
      },
    },
  });
  try {
    await flushPromises();
    expect(read).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(400);
    expect(read).toHaveBeenCalledTimes(2);
    expect(wrapper.get('img').attributes('src')).toBe('blob:preview');
  } finally {
    wrapper.unmount();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  }
});
