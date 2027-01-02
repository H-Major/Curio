import { defineComponent, h, nextTick } from 'vue';
import { flushPromises, mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { responseError } from '@/api/errors';
import { useRunStore } from '@/stores';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import { deferred, workspaceFixture } from '../workspaceFixture';
import type { RunSnapshot } from '@/types/api';

const fixture = workspaceFixture();

it('LAT-05 replays deltas and completion received while the first task snapshot was in flight', async () => {
  const mock = fixture.mock;
  const runs = useRunStore();
  runs.initWs();
  runs.syncSubscriptions([branch_id]);
  await flushPromises();
  const gate = deferred<RunSnapshot>();
  const get = vi.spyOn(mock.api, 'getRun').mockReturnValueOnce(gate.promise);
  const refresh = vi.fn();
  runs.setBranchRefreshHook(refresh);
  const target = { branch_id, run_id };
  mock.emitRawWsEvent({
    ...target,
    type: 'run.status',
    seq: 1,
    status: 'running',
    visible_status: 'running',
  });
  const register = runs.registerNewRun(run_id);
  mock.emitRawWsEvent({ ...target, type: 'run.delta', seq: 2, delta: 'A' });
  mock.emitRawWsEvent({ ...target, type: 'run.delta', seq: 3, delta: 'B' });
  mock.emitRawWsEvent({
    ...target,
    type: 'run.status',
    seq: 4,
    status: 'completed',
    visible_status: 'completed',
  });
  expect(get).toHaveBeenCalledTimes(1);
  gate.resolve({
    ...target,
    message_id: 'q',
    answer_version_id: 'v',
    seq: 2,
    text: 'A',
    status: 'running',
    visible_status: 'running',
    pending_approval: null,
    error: null,
    completed_version_id: null,
    model: null,
    effort: null,
    updated_at: 'now',
  });
  await register;
  await flushPromises();
  expect(runs.runsById[run_id]).toMatchObject({ seq: 4, text: 'AB', visible_status: 'completed' });
  expect(runs.getActiveRunForBranch(branch_id)).toBeNull();
  expect(refresh).toHaveBeenCalledTimes(1);
});

const branch_id = 'b-root',
  run_id = 'latency-run';

function runningSnapshot(): RunSnapshot {
  return {
    run_id,
    branch_id,
    message_id: 'q',
    answer_version_id: 'v',
    seq: 11,
    text: 'A',
    status: 'running',
    visible_status: 'running',
    pending_approval: null,
    error: null,
    completed_version_id: null,
    model: null,
    effort: null,
    updated_at: 'now',
  };
}

it.each(['gateway failure', 'older snapshot'])(
  'recovers the final reply after a gap and %s',
  async (failure) => {
    const mock = fixture.mock;
    const runs = useRunStore();
    runs.initWs();
    runs.syncSubscriptions([branch_id]);
    await flushPromises();
    const run = runningSnapshot();
    runs.applyRunSnapshot(run);
    const refresh = vi.fn();
    runs.setBranchRefreshHook(refresh);
    const get = vi.spyOn(mock.api, 'getRun');
    if (failure === 'older snapshot') get.mockResolvedValueOnce(run);
    else get.mockRejectedValueOnce(responseError(503, { code: 'HOST_UNAVAILABLE' }));
    get.mockResolvedValueOnce({
      ...run,
      seq: 14,
      text: 'ABC',
      status: 'completed',
      visible_status: 'completed',
    });
    vi.useFakeTimers();
    mock.emitRawWsEvent({ type: 'run.delta', run_id, branch_id, seq: 13, delta: 'C' });
    await vi.advanceTimersByTimeAsync(0);
    expect(runs.getActiveRunForBranch(branch_id)?.text).toBe('A');
    mock.emitRawWsEvent({
      type: 'run.status',
      run_id,
      branch_id,
      seq: 14,
      status: 'completed',
      visible_status: 'completed',
    });
    await vi.advanceTimersByTimeAsync(400);
    expect(get).toHaveBeenCalledTimes(2);
    expect(runs.runsById[run_id]).toMatchObject({ text: 'ABC', visible_status: 'completed' });
    expect(runs.getActiveRunForBranch(branch_id)).toBeNull();
    expect(runs.syncingBranches.has(branch_id)).toBe(false);
    expect(runs.syncFailures[branch_id]).toBeUndefined();
    expect(refresh).toHaveBeenCalledExactlyOnceWith(branch_id, expect.any(Promise));
  },
);

async function stream() {
  const mock = fixture.mock;
  const runs = useRunStore();
  runs.initWs();
  runs.syncSubscriptions([branch_id]);
  await flushPromises();
  const run = runningSnapshot();
  runs.applyRunSnapshot(run);
  vi.useFakeTimers();
  const component = defineComponent(
    () => () =>
      h(MessageBubble, {
        branchId: branch_id,
        questionMessageId: 'q',
        questionText: '提问',
        questionCreatedAt: 'now',
        version: null,
        activeRun: runs.runsById[run_id],
      }),
  );
  const view = mount(component);
  const emit = () => {
    for (let seq = 12; seq <= 16; seq++)
      mock.emitRawWsEvent({ type: 'run.delta', run_id, branch_id, seq, delta: String(seq) });
  };
  await nextTick();
  return { mock, runs, run, view, emit };
}

it('LAT-05、09 freezes the last committed sequence even when the store has received five events together', async () => {
  const { mock, runs, run, view, emit } = await stream();
  emit();
  await nextTick();
  expect(runs.runsById[run_id].seq).toBe(16);
  await vi.advanceTimersByTimeAsync(60);
  expect(view.get('.curio-prose').text()).toBe('A1213');
  expect(runs.displayedSeqByRunId[run_id]).toBe(13);
  const cancel = vi
    .spyOn(mock.api, 'cancelRun')
    .mockResolvedValue({
      ...run,
      seq: 17,
      visible_status: 'cancelled',
      status: 'cancelled',
      text: '停止',
    });
  await Promise.all([runs.cancelRun(run_id), runs.cancelRun(run_id)]);
  expect(cancel.mock.calls).toEqual([[run_id, { displayed_seq: 13 }]]);
  await vi.advanceTimersByTimeAsync(300);
  expect(view.get('.curio-prose').text()).toBe('停止');
  view.unmount();
});

it('LAT-09 holds the visible prefix and submission guard while late cancellation is unresolved', async () => {
  const { mock, runs, view, run, emit } = await stream();
  emit();
  await vi.advanceTimersByTimeAsync(60);
  const stop = deferred<RunSnapshot>();
  const cancel = vi.spyOn(mock.api, 'cancelRun').mockReturnValueOnce(stop.promise);
  const sent = runs.cancelRun(run_id);
  await vi.advanceTimersByTimeAsync(140);
  expect(view.get('.curio-prose').text()).toBe('A1213');
  expect(runs.displayedSeqByRunId[run_id]).toBe(13);
  mock.emitRawWsEvent({
    type: 'run.status',
    run_id,
    branch_id,
    seq: 17,
    status: 'completed',
    visible_status: 'completed',
  });
  await nextTick();
  expect(runs.stoppingRun(branch_id)).toBe(run_id);
  expect(runs.isRunCancelledLocallyOrVisibly(run_id)).toBe(true);
  expect(cancel.mock.calls).toEqual([[run_id, { displayed_seq: 13 }]]);
  stop.resolve({ ...run, status: 'completed', visible_status: 'cancelled', seq: 18, text: '残文' });
  await sent;
  await nextTick();
  expect(runs.stoppingRun(branch_id)).toBeUndefined();
  expect(view.get('.curio-prose').text()).toBe('残文');
  view.unmount();
});

it('LAT-09 retains the original sequence for automatic recovery when a stop is not confirmed', async () => {
  const { mock, runs, view, run, emit } = await stream();
  const cancel = vi
    .spyOn(mock.api, 'cancelRun')
    .mockRejectedValueOnce(new Error('超时'))
    .mockResolvedValueOnce({ ...run, seq: 18, status: 'cancelled', visible_status: 'cancelled' });
  const snapshot = deferred<RunSnapshot>();
  vi.spyOn(mock.api, 'getRun').mockReturnValueOnce(snapshot.promise);
  const pending = runs.cancelRun(run_id);
  emit();
  await vi.advanceTimersByTimeAsync(180);
  expect(cancel).toHaveBeenCalledTimes(1);
  snapshot.resolve(run);
  await pending;
  expect(runs.stopping[run_id]).toBeUndefined();
  expect(cancel.mock.calls).toEqual([
    [run_id, { displayed_seq: 11 }],
    [run_id, { displayed_seq: 11 }],
  ]);
  view.unmount();
});

it('LAT-05 replacement, approval and a terminal event discard the pending tail immediately', async () => {
  const { mock, view, emit } = await stream();
  emit();
  await vi.advanceTimersByTimeAsync(60);
  mock.emitRawWsEvent({ type: 'run.replace', run_id, branch_id, seq: 17, text: '' });
  await nextTick();
  expect(view.get('.curio-prose').text()).toBe('');
  for (let seq = 18; seq < 22; seq++)
    mock.emitRawWsEvent({ type: 'run.delta', run_id, branch_id, seq, delta: 'x' });
  mock.emitRawWsEvent({
    type: 'approval.requested',
    run_id,
    branch_id,
    seq: 22,
    approval_id: 'a',
    capability: 'web_search',
    expires_at: 'later',
  });
  await nextTick();
  expect(view.get('.curio-prose').text()).toBe('xxxx');
  mock.emitRawWsEvent({
    type: 'run.status',
    run_id,
    branch_id,
    seq: 23,
    status: 'completed',
    visible_status: 'completed',
  });
  await vi.advanceTimersByTimeAsync(200);
  expect(view.get('.curio-prose').text()).toBe('xxxx');
  view.unmount();
});
