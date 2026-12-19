import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { ThrottledRenderController, type StreamFrame } from '@/engine/throttledRenderer';
import { deferred } from '../workspaceFixture';

function renderer() {
  const frames: Array<[number, number | undefined, string]> = [];
  const ctrl = new ThrottledRenderController({
    onRendered: (result, position) => frames.push([performance.now(), position?.seq, result.html]),
  });
  function show(seq: number, text: string, lengths: number[] = [], other?: Partial<StreamFrame>) {
    const edges = lengths.map((end, index) => ({ seq: seq - lengths.length + index + 1, end }));
    ctrl.schedule(text, { streaming: true }, { runId: 'r', versionId: 'v', seq, edges, ...other });
  }
  return { ctrl, frames, show };
}

describe('LAT-05 rendering on received event boundaries', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('immediate first text, two then five deltas, no artificial tail or single-packet slicing', () => {
    const { show, frames, ctrl } = renderer();
    show(0, '');
    show(1, 'a', [1]);
    expect(frames.at(-1)?.[2]).toContain('a');
    show(3, 'abc', [2, 3]);
    vi.advanceTimersByTime(59);
    expect(frames.at(-1)?.[1]).toBe(1);
    vi.advanceTimersByTime(1);
    expect(frames.at(-1)?.[2]).toContain('ab<');
    vi.advanceTimersByTime(40);
    expect(frames.at(-1)?.[2]).toContain('abc<');
    show(8, 'abcdefgh', [4, 5, 6, 7, 8]);
    vi.advanceTimersByTime(100);
    expect(frames.slice(-3).map(([t, n]) => [t, n])).toEqual([
      [120, 5],
      [160, 7],
      [200, 8],
    ]);
    vi.advanceTimersByTime(3000);
    expect(frames).toHaveLength(7);
    show(9, 'abcdefgh' + '字'.repeat(8000), [8008]);
    expect(frames.at(-1)?.[2]).toContain('字'.repeat(8000));
    expect(vi.getTimerCount()).toBe(0);
    ctrl.dispose();
  });

  it('catches up when backlogged, on reduced motion, empty replacement, version change or completion', () => {
    const { show, frames, ctrl } = renderer();
    show(10, 'a');
    show(15, 'abcdef', [2, 3, 4, 5, 6]);
    vi.advanceTimersByTime(60);
    expect(frames.at(-1)?.[1]).toBe(12);
    show(16, 'abcdefg', [7]);
    expect(frames.at(-1)?.[1]).toBe(16);
    show(18, 'abcdefghi', [8, 9], { immediate: true });
    expect(frames.at(-1)?.[1]).toBe(18);
    show(19, '');
    expect(frames.at(-1)?.[2]).toBe('');
    show(20, 'corrected', [9]);
    show(21, 'other', [5], { versionId: 'v2' });
    expect(frames.at(-1)?.[2]).toContain('other');
    show(23, 'other12', [6, 7], { versionId: 'v2' });
    ctrl.schedule('定稿', { streaming: false });
    vi.advanceTimersByTime(500);
    expect(frames.at(-1)?.[2]).toContain('定稿');
    ctrl.dispose();
  });

  it('drops delayed highlighting after a new answer or unmount', async () => {
    const { ctrl, frames, show } = renderer();
    const late = deferred<string>();
    ctrl.schedule('```ts\nconst x = 1\n```', { codeHighlighter: () => late.promise });
    show(1, '新版本');
    ctrl.dispose();
    late.resolve('old');
    await vi.advanceTimersByTimeAsync(100);
    expect(frames.at(-1)?.[2]).toContain('新版本');
  });
});
