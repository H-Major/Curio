import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { protectReload } from '@/lib/developmentReload';
import { trackWrite } from '@/lib/developmentWrites';
import { useAuthStore } from '@/stores/auth';
import { useBranchStore, useProjectStore } from '@/stores';
import { responseError } from '@/api/errors';

let dispose: () => void;
let listeners: Record<string, () => Promise<void>>;
const check = vi.fn();
const probe = vi.fn();
const refresh = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  setActivePinia(createPinia());
  const auth = useAuthStore();
  auth.view = {
    entry: 'local',
    state: 'authenticated',
    user: { id: 'a', role: 'admin' },
    session: { id: 's' },
  } as never;
  auth.masked = false;
  vi.spyOn(auth, 'check').mockImplementation(check);
  vi.spyOn(useProjectStore(), 'refresh').mockImplementation(refresh);
  vi.stubGlobal('fetch', probe.mockResolvedValue({ status: 204 }));
  listeners = {};
  protectReload(
    {
      on(name, guard) {
        listeners[name] = guard;
      },
      dispose(cb) {
        dispose = cb;
      },
    },
    auth,
  );
});

it('rechecks public sessions and the library without requesting the local readiness probe', async () => {
  const auth = useAuthStore();
  auth.view = { ...auth.view!, entry: 'public' };
  check.mockImplementationOnce(() => {
    auth.failed = true;
  });
  check.mockImplementationOnce(() => {
    auth.failed = false;
  });
  const done = vi.fn();
  void listeners['vite:ws:disconnect']().then(done);
  await vi.advanceTimersByTimeAsync(100);
  expect(check).toHaveBeenCalledOnce();
  expect(refresh).not.toHaveBeenCalled();
  expect(done).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1000);
  expect(check).toHaveBeenCalledTimes(2);
  expect(refresh).toHaveBeenCalledOnce();
  expect(probe).not.toHaveBeenCalled();
  expect(done).toHaveBeenCalledOnce();
});

afterEach(async () => {
  dispose();
  await vi.advanceTimersByTimeAsync(1000);
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it('blocks both Vite refresh paths until the same site, identity and library are available', async () => {
  probe.mockResolvedValueOnce({ status: 503 });
  refresh.mockRejectedValueOnce(new Error('offline'));
  const done = vi.fn();
  const pending = listeners['vite:ws:disconnect']();
  expect(listeners['vite:beforeFullReload']()).toBe(pending);
  void pending.then(done);
  await vi.advanceTimersByTimeAsync(100);
  expect(check).not.toHaveBeenCalled();
  expect(probe).toHaveBeenCalledWith(
    '/api/v1/health/ready',
    expect.objectContaining({ credentials: 'omit', mode: 'same-origin' }),
  );
  await vi.advanceTimersByTimeAsync(1000);
  expect(check).toHaveBeenCalledOnce();
  expect(refresh).toHaveBeenCalledOnce();
  expect(done).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1000);
  expect(done).toHaveBeenCalledOnce();
  expect(document.body.textContent).toBe('');
});

it('waits for composition, local drafts, pending writes and dialogs without resubmitting', async () => {
  const slot = useBranchStore().getQuestionDraft('hidden');
  slot.hasUnsyncedText = true;
  const done = vi.fn();
  document.dispatchEvent(new Event('compositionstart'));
  void listeners['vite:beforeFullReload']().then(done);
  await vi.advanceTimersByTimeAsync(1100);
  expect(check).not.toHaveBeenCalled();
  document.dispatchEvent(new Event('compositionend'));
  await vi.advanceTimersByTimeAsync(1100);
  expect(done).not.toHaveBeenCalled();
  expect(refresh).toHaveBeenCalledOnce();
  slot.hasUnsyncedText = false;
  const dialog = document.body.appendChild(document.createElement('div'));
  dialog.setAttribute('aria-modal', 'true');
  await vi.advanceTimersByTimeAsync(600);
  expect(done).not.toHaveBeenCalled();
  dialog.remove();
  let resolve!: () => void;
  const request = trackWrite(new Promise<void>((finish) => (resolve = finish)));
  await vi.advanceTimersByTimeAsync(600);
  expect(done).not.toHaveBeenCalled();
  resolve();
  await request;
  await vi.advanceTimersByTimeAsync(600);
  expect(done).toHaveBeenCalledOnce();
});

it('never clears a page after an ambiguous write', async () => {
  await expect(trackWrite(Promise.reject(responseError(0)))).rejects.toMatchObject({
    ambiguous: true,
  });
  const done = vi.fn();
  void listeners['vite:ws:disconnect']().then(done);
  await vi.advanceTimersByTimeAsync(2000);
  expect(done).not.toHaveBeenCalled();
  expect(document.body.textContent).toContain('手动刷新');
});
