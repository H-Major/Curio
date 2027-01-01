import type { Transcript } from '@/api/auth';
import { encodeOpus } from './opus';

interface Session {
  signal: AbortSignal;
  transcribe: (audio: ArrayBuffer, opus: boolean) => Promise<Transcript>;
  preview: (text: string) => void;
  fail: (error: unknown) => void;
}

const phases = ['segment', 'captureEnd', 'finish'] as const;

// Only this recording's timings, in the browser Performance panel. Never include
// audio, text, exceptions, identifiers or URLs in User Timing entries.
export function measureSpeech(
  phase: (typeof phases)[number],
  start: number,
  detail?: Record<string, number | string>,
) {
  try {
    performance.measure?.('curio.speech.' + phase, { start, detail });
  } catch {
    // User Timing Level 3 is optional in older WebViews.
  }
}

export class SpeechPipeline {
  parallel = false;
  private commits: Promise<void>[] = [];
  private stopped = false;
  private gap = false;

  constructor(private readonly session: Session) {
    for (const phase of phases) performance.clearMeasures?.('curio.speech.' + phase);
  }

  private async submit(pcm: ArrayBuffer, index: number, queued: number) {
    const { signal, transcribe } = this.session;
    const started = performance.now();
    const opus = this.parallel ? await encodeOpus(pcm, signal) : null;
    signal.throwIfAborted();
    const audio = opus ?? pcm;
    const sent = performance.now();
    let response: Transcript | undefined;
    try {
      response = await transcribe(audio, !!opus);
      return response.text;
    } finally {
      measureSpeech('segment', queued, {
        index,
        codec: opus ? 'opus' : 'pcm',
        bytes: audio.byteLength,
        queueMs: Math.round(started - queued),
        encodeMs: Math.round(sent - started),
        requestMs: Math.round(performance.now() - sent),
        outcome: response ? 'ok' : signal.aborted ? 'cancelled' : 'failed',
        ...response?.timing,
      });
    }
  }

  enqueue(pcm: ArrayBuffer) {
    const { signal, preview, fail } = this.session;
    if (signal.aborted || this.stopped) return;
    const queued = performance.now();
    const index = this.commits.length;
    // At most one request may overtake its predecessor. Only release a slot
    // after ordered delivery, even if a later segment returned immediately.
    const slot = this.commits.at(this.parallel ? -2 : -1);
    const previous = this.commits.at(-1);
    const upload = Promise.resolve(slot)
      .then(async () => {
        if (signal.aborted || this.stopped) return;
        return { text: await this.submit(pcm, index, queued) };
      })
      .catch((error: unknown) => {
        // Stop capturing immediately, but let any earlier text reach the draft.
        if (!signal.aborted && !this.stopped) {
          this.stopped = true;
          fail(error);
        }
      });
    const commit = Promise.resolve(previous).then(async () => {
      if (signal.aborted || this.gap) return;
      const result = await upload;
      if (signal.aborted) return;
      if (!result) this.gap = true;
      else preview(result.text);
    });
    this.commits.push(commit);
  }

  drain() {
    return this.commits.at(-1);
  }
}
