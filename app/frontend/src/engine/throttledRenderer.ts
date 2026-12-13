import {
  type RenderMarkdownOptions,
  type RenderedMarkdownResult,
  renderMarkdownAsync,
  renderMarkdownSync,
} from './markdown';

export interface ThrottledRendererCallbacks {
  onRendered: (result: RenderedMarkdownResult) => void;
}

/**
 * 纯 TypeScript 节流流式渲染控制器：
 * - 流式推送高频到达时按 intervalMs 节流渲染（含尾帧保证）
 * - 完整态先同步输出 KaTeX + 基础结构，再异步升级 Shiki / Mermaid，并通过 generation 防止旧异步结果覆盖新内容
 */
export class ThrottledRenderController {
  private readonly intervalMs: number;
  private readonly callbacks: ThrottledRendererCallbacks;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private lastRunAt = 0;
  private generation = 0;
  private pending: { markdown: string; options: RenderMarkdownOptions } | null = null;

  constructor(callbacks: ThrottledRendererCallbacks, intervalMs = 60) {
    this.callbacks = callbacks;
    this.intervalMs = intervalMs;
  }

  public schedule(markdown: string, options: RenderMarkdownOptions = {}): void {
    const streaming = options.streaming ?? false;
    if (!streaming) {
      this.clearTimer();
      this.pending = null;
      this.execute(markdown, options);
      return;
    }

    const now = Date.now();
    const elapsed = now - this.lastRunAt;
    if (elapsed >= this.intervalMs) {
      this.clearTimer();
      this.pending = null;
      this.execute(markdown, options);
      return;
    }

    this.pending = { markdown, options };
    if (!this.timer) {
      this.timer = setTimeout(() => {
        this.timer = null;
        if (this.pending) {
          const next = this.pending;
          this.pending = null;
          this.execute(next.markdown, next.options);
        }
      }, this.intervalMs - elapsed);
    }
  }

  public dispose(): void {
    this.clearTimer();
    this.pending = null;
    this.generation += 1;
  }

  private clearTimer(): void {
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }

  private execute(markdown: string, options: RenderMarkdownOptions): void {
    this.lastRunAt = Date.now();
    const gen = ++this.generation;
    const syncResult = renderMarkdownSync(markdown, options);
    this.callbacks.onRendered(syncResult);

    if (!options.streaming && syncResult.hasAsyncBlocks) {
      void renderMarkdownAsync(markdown, options).then((asyncResult) => {
        if (gen !== this.generation) return;
        this.callbacks.onRendered(asyncResult);
      });
    }
  }
}
