import {
  type RenderMarkdownOptions,
  type RenderedMarkdownResult,
  renderMarkdownAsync,
  renderMarkdownSync,
} from './markdown';

export interface RenderPosition {
  runId: string;
  versionId: string;
  seq: number;
}

export interface AppendBoundary {
  seq: number;
  end: number;
}

export interface StreamFrame extends RenderPosition {
  edges: readonly AppendBoundary[];
  immediate?: boolean;
}

export interface ThrottledRendererCallbacks {
  onRendered: (result: RenderedMarkdownResult, position?: RenderPosition) => void;
}
interface RenderRequest {
  markdown: string;
  options: RenderMarkdownOptions;
  frame?: StreamFrame;
}

// One monotonic schedule, including the optional two trailing frames. Deltas
// stay intact: Markdown is always a prefix ending at a received event boundary.
export class ThrottledRenderController {
  private timer: ReturnType<typeof setTimeout> | undefined;
  private lastRunAt = -Infinity;
  private generation = 0;
  private pending?: RenderRequest;
  private last?: RenderPosition;
  private empty = true;
  private batching = false;

  constructor(
    private readonly callbacks: ThrottledRendererCallbacks,
    private readonly intervalMs = 60,
  ) {}

  public schedule(
    markdown: string,
    options: RenderMarkdownOptions = {},
    frame?: StreamFrame,
  ): void {
    const request = { markdown, options, frame };
    const now = performance.now();
    if (
      !options.streaming ||
      this.batching ||
      (frame &&
        (frame.immediate ||
          !frame.edges.length ||
          frame.runId !== this.last?.runId ||
          frame.versionId !== this.last?.versionId ||
          frame.seq <= this.last.seq))
    ) {
      this.clear();
      this.lastRunAt = now;
      this.paint(request);
      return;
    }
    this.pending = request;
    const time = frame && this.empty ? now : Math.max(now, this.lastRunAt + this.intervalMs);
    if (time === now) this.flush(time);
    else if (this.timer === undefined) {
      this.timer = setTimeout(() => this.flush(time), Math.ceil(time - now));
    }
  }

  private flush(time: number) {
    const request = this.pending;
    this.clear();
    if (!request) return;
    const frame = request.frame;
    this.lastRunAt = time;
    const edges = frame?.edges.filter((edge) => edge.seq > (this.last?.seq ?? -1));
    if (
      !frame ||
      !edges ||
      edges.length < 2 ||
      !this.last ||
      edges[0].seq !== this.last.seq + 1 ||
      edges.at(-1)?.seq !== frame.seq ||
      edges.at(-1)?.end !== request.markdown.length ||
      performance.now() >= time + 100
    ) {
      this.paint(request);
      return;
    }
    const parts = Math.min(3, edges.length);
    const batch = (index: number) => {
      if (index === parts - 1 || performance.now() >= time + 100) {
        this.clear();
        this.paint(request);
        return;
      }
      this.batching = true;
      const size = Math.floor(edges.length / parts);
      const end = size * (index + 1) + Math.min(index + 1, edges.length % parts);
      const nextAt = time + 40 * (index + 1);
      this.timer = setTimeout(
        () => batch(index + 1),
        Math.max(0, Math.ceil(nextAt - performance.now())),
      );
      this.paint(request, edges[end - 1]);
    };
    batch(0);
  }

  public dispose(): void {
    this.clear();
    this.generation++;
  }

  private clear() {
    clearTimeout(this.timer);
    this.pending = this.timer = undefined;
    this.batching = false;
  }

  private paint({ markdown, options, frame }: RenderRequest, edge?: AppendBoundary) {
    const gen = ++this.generation;
    const text = edge ? markdown.slice(0, edge.end) : markdown;
    const position = frame && {
      runId: frame.runId,
      versionId: frame.versionId,
      seq: edge?.seq ?? frame.seq,
    };
    this.empty = !text;
    this.last = position;
    const result = renderMarkdownSync(text, options);
    this.callbacks.onRendered(result, position);
    if (!options.streaming && result.hasAsyncBlocks) {
      void renderMarkdownAsync(text, options).then((upgraded) => {
        if (gen === this.generation) this.callbacks.onRendered(upgraded, position);
      });
    }
  }
}
