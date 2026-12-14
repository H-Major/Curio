import { describe, expect, it, vi } from 'vitest';
import {
  ThrottledRenderController,
  extractPlainTextFromMarkdown,
  renderMarkdownAsync,
  renderMarkdownSync,
} from '@/engine';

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

  it('renders bare [ ... ] formulas, \\[...\\], and \\(...\\) without breaking links, checkboxes, or inline code', () => {
    const md = [
      '[ L_{\\mathrm{sph}} =|c_\\mu-c_\\nu|2-r\\mu-r_\\nu ]，[ L_{\\mathrm{sync}} =d_{\\mathrm{chord}}-\\varepsilon_\\mu-\\varepsilon_\\nu ]，[ d_{\\mathrm{chk}}=d_{\\mathrm{safe}}+e_i+e_q ]，[ v(t_0)=2.13\\ \\mathrm{m/s} ]',
      '',
      '[ E_{\\mathrm{total}} = \\frac{1}{2} m v^2 + m g h ]',
      '',
      '标准定界符：\\(a_1 + b_1 = c_1\\) 与独立块：',
      '',
      '\\[',
      '\\sum_{i=1}^{n} x_i = S_n',
      '\\]',
      '',
      '- [x] 完成项与 [示例链接_a_1](https://example.com) 及数组 [1, 2, 3]',
      '- 行内代码保留字面：`[ v(t_0)=2.13\\ \\mathrm{m/s} ]` 与标识符 [foo_bar = 1]',
      '- 注释括号保留：[参见 x_0 = 1] 与索引 arr[i_0] 与 Windows 路径 [C:\\Users\\demo]',
    ].join('\n');

    const { html, fallbackCount } = renderMarkdownSync(md);
    expect(fallbackCount).toBe(0);
    // 4 个行内 [] + 1 个行内 \() = 5 个行内数学公式
    expect(html.match(/curio-math-inline/g)?.length).toBe(5);
    // 1 个独立 [] + 1 个独立 \[\] = 2 个块级数学公式
    expect(html.match(/curio-math-block/g)?.length).toBe(2);
    expect(html).toContain('href="https://example.com"');
    expect(html).toContain('[1, 2, 3]');
    expect(html).toContain('[foo_bar = 1]');
    expect(html).toContain('[参见 x_0 = 1]');
    expect(html).toContain('arr[i_0]');
    expect(html).toContain('[C:\\Users\\demo]');
    expect(html).toContain('<code>[ v(t_0)=2.13\\ \\mathrm{m/s} ]</code>');

    const plain = extractPlainTextFromMarkdown(md);
    expect(plain).not.toContain('\\mathrm{sph}');
    expect(plain).not.toContain('\\sum_{i=1}^{n}');
    expect(plain).toContain('示例链接a1');
    expect(plain).toContain('[1, 2, 3]');
  });

  it('passes selected markdownTheme to code highlighter and resolves Shiki themes per preset', async () => {
    const spy = vi.fn(async (code: string, _lang: string, _theme: 'light' | 'dark') => {
      return `<pre><code>${code}</code></pre>`;
    });

    await renderMarkdownAsync('```ts\nconst a = 1;\n```', {
      theme: 'dark',
      markdownTheme: 'ocean',
      codeHighlighter: spy,
    });

    expect(spy).toHaveBeenCalledWith('const a = 1;', 'ts', 'dark', 'ocean');

    const realHighlighted = await renderMarkdownAsync('```ts\nconst a = 1;\n```', {
      theme: 'light',
      markdownTheme: 'codex',
    });
    expect(realHighlighted.fallbackCount).toBe(0);
    expect(realHighlighted.html).toContain('curio-code-block');

    const kanagawaLight = await renderMarkdownAsync('```ts\nconst wave = 1;\n```', {
      theme: 'light',
      markdownTheme: 'kanagawa',
    });
    expect(kanagawaLight.fallbackCount).toBe(0);
    expect(kanagawaLight.html).toContain('curio-code-block');
  });

  it('supports dense math derivations (>80 formulas) and falls back inline formulas inline when limit is exceeded', () => {
    const denseItems = Array.from(
      { length: 120 },
      (_, idx) => `$\\hat{\\mathbf p}_${idx}(t)$`,
    ).join('，');
    const denseRes = renderMarkdownSync(denseItems);
    expect(denseRes.fallbackCount).toBe(0);
    expect(denseRes.html.match(/curio-math-inline/g)?.length).toBe(120);
    expect(denseRes.html).not.toContain('公式数量超出单条上限');

    const cappedInline = renderMarkdownSync('$a$，$b$，$\\hat{\\mathbf p}_i(t)$', {
      maxMathBlocks: 2,
    });
    expect(cappedInline.fallbackCount).toBe(1);
    expect(cappedInline.html).toContain('curio-fallback-inline');
    expect(cappedInline.html).not.toContain('<div class="curio-fallback-block"');

    const cappedBlock = renderMarkdownSync('$$a$$\n\n$$b$$\n\n$$\\hat{\\mathbf p}_i(t)$$', {
      maxMathBlocks: 2,
    });
    expect(cappedBlock.fallbackCount).toBe(1);
    expect(cappedBlock.html).toContain('公式数量超出单条上限（源码）');
    expect(cappedBlock.html).toContain('curio-fallback-block');
  });
});
