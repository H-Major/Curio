import { workspacePinia } from './workspaceAccount';
import { setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { hasLocalWork, hasPendingWork, subscribeToBuilds } from '@/composables/useLauncherUpdates';
import { useBranchStore, useRunStore } from '@/stores';

const current = 'a'.repeat(64);
const next = 'b'.repeat(64);
const latest = 'c'.repeat(64);
const streams: Stream[] = [];
class Stream {
  static CLOSED = 2;
  readyState = 1;
  onmessage?: (event: { data: string }) => void;
  onerror?: () => void;
  close = vi.fn();
  constructor(url: string) {
    expect(url).toBe('/__curio/updates');
    streams.push(this);
  }
}

const reload = vi.fn();
let stop: () => void;
let busy = false;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('EventSource', Stream);
  vi.spyOn(document, 'readyState', 'get').mockReturnValue('complete');
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  history.replaceState({ position: 7 }, '');
  busy = false;
  streams.length = 0;
  stop = subscribeToBuilds(current, () => busy, reload);
});

afterEach(() => {
  stop();
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it('waits through editing and dialogs, coalesces updates and avoids reloading a stale response twice', () => {
  const notify = (data: string) => streams[0].onmessage?.({ data });
  notify(current);
  notify('invalid');
  vi.advanceTimersByTime(2000);
  expect(reload).not.toHaveBeenCalled();
  document.dispatchEvent(new Event('compositionstart'));
  notify(next);
  vi.advanceTimersByTime(1000);
  expect(reload).not.toHaveBeenCalled();
  const field = document.body.appendChild(document.createElement('textarea'));
  field.value = '正在输入';
  field.focus();
  field.dispatchEvent(new Event('input', { bubbles: true }));
  document.dispatchEvent(new Event('compositionend'));
  notify(latest);
  vi.advanceTimersByTime(1000);
  expect(reload).not.toHaveBeenCalled();
  field.blur();
  busy = true;
  vi.advanceTimersByTime(1000);
  expect(reload).not.toHaveBeenCalled();
  busy = false;
  vi.advanceTimersByTime(1000);
  expect(reload).toHaveBeenCalledTimes(1);
  expect(history.state).toEqual({ position: 7, curioReload: latest });
  stop();
  stop = subscribeToBuilds(current, () => false, reload);
  streams[1].onmessage?.({ data: latest });
  vi.advanceTimersByTime(1000);
  expect(reload).toHaveBeenCalledTimes(1);
});

it('allows an untouched restored draft to receive autofocus without delaying refresh', () => {
  const field = document.body.appendChild(document.createElement('textarea'));
  field.value = '已保存的草稿';
  field.focus();
  streams[0].onmessage?.({ data: next });
  vi.advanceTimersByTime(1000);
  expect(reload).toHaveBeenCalledOnce();
});

it('discards a pending reload on disconnect or hide and reconciles after reconnect', () => {
  streams[0].onmessage?.({ data: next });
  streams[0].onerror?.();
  vi.advanceTimersByTime(1500);
  expect(reload).not.toHaveBeenCalled();
  streams[0].onmessage?.({ data: next });
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
  document.dispatchEvent(new Event('visibilitychange'));
  expect(streams[0].close).toHaveBeenCalledOnce();
  vi.advanceTimersByTime(35000);
  expect(streams).toHaveLength(1);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  document.dispatchEvent(new Event('visibilitychange'));
  streams[1].onmessage?.({ data: current });
  vi.advanceTimersByTime(1000);
  expect(reload).not.toHaveBeenCalled();
  streams[1].readyState = Stream.CLOSED;
  streams[1].onerror?.();
  vi.advanceTimersByTime(30000);
  streams[2].onmessage?.({ data: latest });
  vi.advanceTimersByTime(1000);
  expect(reload).toHaveBeenCalledOnce();
  stop();
  window.dispatchEvent(new Event('online'));
  expect(streams).toHaveLength(3);
});

it('protects hidden drafts, local uploads, pending requests and both visible runs', () => {
  setActivePinia(workspacePinia());
  const branches = useBranchStore();
  const runs = useRunStore();
  expect(hasPendingWork()).toBe(false);
  branches.sessions.hidden = {
    project: 'hidden',
    library: 'test',
    state: 'failed',
    text: '暂存',
    composing: false,
  };
  expect(hasPendingWork()).toBe(true);
  delete branches.sessions.hidden;
  const slot = branches.getQuestionDraft('hidden');
  slot.hasUnsyncedText = true;
  expect(hasPendingWork()).toBe(true);
  expect(hasLocalWork()).toBe(true);
  slot.hasUnsyncedText = false;
  slot.uploads.push({
    state: 'uploading',
    hasLocalFile: true,
    sizeBytes: 15,
    name: 'file',
    uploadId: 'u',
    attachment: null,
    progress: 0,
    error: null,
    justCompleted: false,
  });
  expect(hasPendingWork()).toBe(true);
  slot.uploads[0].state = 'ready';
  expect(hasPendingWork()).toBe(false);
  branches.commands.hidden = {
    kind: 'question',
    stage: 'sending',
    library: 'test',
    branch: 'hidden',
    key: 'k',
    originalCount: 0,
  };
  expect(hasPendingWork()).toBe(true);
  delete branches.commands.hidden;
  runs.stopping.pending = { displayed: 0 };
  expect(hasPendingWork()).toBe(true);
  delete runs.stopping.pending;
  branches.currentBranchId = 'a';
  branches.secondaryBranchId = 'b';
  for (const id of ['a', 'b']) {
    runs.activeRunIdByBranch[id] = 'run';
    expect(hasPendingWork()).toBe(true);
    expect(hasLocalWork()).toBe(false);
    delete runs.activeRunIdByBranch[id];
    expect(hasPendingWork()).toBe(false);
  }
});
