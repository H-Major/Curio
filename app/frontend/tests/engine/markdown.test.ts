import { describe, expect, it, vi } from 'vitest';
import { ThrottledRenderController, renderMarkdownAsync, renderMarkdownSync } from '@/engine';

describe('markdown rendering engine & single-block fallback', () => {
  it('disables raw HTML, blocks unsafe links and remote images, and keeps safe links isolated', () => {
    const md = [
      '正常文本 <script>alert("xss")</script> <img src="https://evil.test/x.png" onerror="alert(1)">',
      '',
      '[危险链接](javascript:alert(1)) 与 [安全链接](https://example.com/docs)',
      '',
      '![示例图](https://remote.example/photo.png)',
    ].join('\n');

    const { html } = renderMarkdownSync(md);
    expect(html).not.toContain('<script');
    expect(html).not.toContain('<img');
    expect(html).not.toContain('href="javascript:');
    expect(html).toContain('href="https://example.com/docs"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('curio-blocked-image');
  });

  it('renders valid KaTeX and degrades only a single malformed math/mermaid/code block', async () => {
    const md = [
      '前置段落保留完整。',
      '',
      '正确公式：$a^2 + b^2 = c^2$',
      '',
      '$$\\brokencommand{$$',
      '',
      '```mermaid',
      'invalid mermaid syntax',
      '```',
      '',
      '```ts',
      'const ok = 42;',
      '```',
      '',
      '尾部段落不受影响。',
    ].join('\n');

    const res = await renderMarkdownAsync(md, {
      mermaidRenderer: async () => {
        throw new Error('mermaid parse error');
      },
      codeHighlighter: async () => {
        throw new Error('shiki failure');
      },
    });

    expect(res.html).toContain('前置段落保留完整。');
    expect(res.html).toContain('尾部段落不受影响。');
    expect(res.html).toContain('katex');
    expect(res.fallbackCount).toBe(3);
    expect(res.html).toContain('数学公式渲染降级（源码）');
    expect(res.html).toContain('图表渲染降级（Mermaid 源码）');
    expect(res.html).toContain('代码高亮降级（ts 源码）');
  });

  it('throttles rapid streaming deltas and renders trailing chunk', async () => {
    vi.useFakeTimers();
    const outputs: string[] = [];
    const ctrl = new ThrottledRenderController(
      {
        onRendered: (res) => outputs.push(res.html),
      },
      50,
    );

    ctrl.schedule('片段1', { streaming: true });
    ctrl.schedule('片段1 片段2', { streaming: true });
    ctrl.schedule('片段1 片段2 片段3', { streaming: true });

    expect(outputs.length).toBe(1);
    vi.advanceTimersByTime(60);
    expect(outputs.length).toBe(2);
    expect(outputs[1]).toContain('片段1 片段2 片段3');

    ctrl.dispose();
    vi.useRealTimers();
  });
});
