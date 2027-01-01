import DOMPurify from 'dompurify';
import { describe, expect, it, vi } from 'vitest';
import {
  ThrottledRenderController,
  buildSelectableTextModel,
  extractAnchorFromRange,
  extractPlainTextFromMarkdown,
  renderMarkdownAsync,
  renderMarkdownSync,
  sanitizeRenderedHtml,
} from '@/engine';

describe('markdown rendering engine & single-block fallback', () => {
  it('maps only Markdown file tasks to original offsets across block extraction and highlighting', async () => {
    const raw = [
      '📋 [ ] 普通文本 `- [x] 示例`',
      '',
      '    - [ ] 缩进代码',
      '',
      '```md',
      '- [ ] 示例',
      '```',
      '',
      '$$',
      'x = 1',
      '$$',
      '',
      '- [ ] **示例**',
      '  1. [X] 示例',
      '',
      '> + [x] 示例',
      '',
      '<input type="checkbox"> [文件](./file.md) [外链](https://example.org)',
    ].join('\r\n');
    const options = { filePreview: true, codeHighlighter: async () => '<pre>highlighted</pre>' };
    for (const { html } of [renderMarkdownSync(raw, options), await renderMarkdownAsync(raw, options)]) {
      const root = document.createElement('div');
      root.innerHTML = html;
      const items = Array.from(root.querySelectorAll('li[data-task-offset]'));
      expect(items.map((item) => Number(item.getAttribute('data-task-offset')))).toEqual([
        raw.indexOf('[ ] **') + 1,
        raw.indexOf('[X]') + 1,
        raw.lastIndexOf('[x]') + 1,
      ]);
      expect(items[0].querySelector('strong')?.textContent).toBe('示例');
      expect(root.querySelector('input')).toBeNull();
      expect(Array.from(root.querySelectorAll('a[href]'), (link) => link.getAttribute('href')))
        .toEqual(['https://example.org']);
    }
    expect(renderMarkdownSync(raw).html).not.toContain('data-task-offset');
  });

  it('流式末尾只预览未闭合链接的标签，保留分段、字面文本及最终原文', () => {
    const tail = '[说明](https://example.org/a_(b)/';
    const render = (source: string, streaming = true) => {
      const el = document.createElement('div');
      el.innerHTML = renderMarkdownSync(source, { streaming }).html;
      return el;
    };
    const preview = render(tail);
    expect(preview.textContent?.trim()).toBe('说明');
    expect(preview.querySelector('a')).toBeNull();
    expect(render(tail + ')').querySelector('a')?.getAttribute('href')).toBe('https://example.org/a_(b)/');
    expect(render(tail, false).textContent).toContain(tail);
    expect(render('`' + tail + '`').querySelector('code')?.textContent).toBe(tail);
    expect(render('\\' + tail).textContent).toContain(tail);
    expect(render(tail + '\n\n下一段').textContent).toContain(tail);
    const result = renderMarkdownSync('前文\n\n' + tail, { streaming: true, splitOffsets: [4] });
    expect(result.segments?.[0]).toContain('前文');
    expect(result.segments?.[1]).toContain('说明');
    expect(result.html).not.toContain('example.org');
  });

  it('keeps short file links on the answer and blocks relative navigation into a branch', () => {
    const { html } = renderMarkdownSync(
      '[下载](qa.txt) [副本](./qa.txt) [项目](../qa.txt) [目录](project/qa.txt)',
    );
    expect(html.match(/href="#ct-output\/qa.txt"/g)).toHaveLength(2);
    expect(html).not.toContain('href="../qa.txt"');
    expect(html).not.toContain('href="project/qa.txt"');
  });

  it('disables raw HTML, blocks unsafe links, and keeps safe links isolated', () => {
    const md = [
      '正常文本 <script>alert("xss")</script> <img src="https://evil.test/x.png" onerror="alert(1)">',
      '',
      '[危险链接](javascript:alert(1)) 与 [安全链接](https://example.com/docs)',
    ].join('\n');

    const { html } = renderMarkdownSync(md);
    expect(html).not.toContain('<script');
    expect(html).not.toContain('<img');
    expect(html).not.toContain('href="javascript:');
    expect(html).toContain('href="https://example.com/docs"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
  });

  it('renders Markdown images in messages and previews without shifting selection offsets', async () => {
    const source = [
      '👋前![示例图](https://remote.example/photo.png "说明")后',
      '',
      '| 图 |',
      '| --- |',
      '| 甲![本地](/logo.png)乙 |',
    ].join('\n');
    for (const { html } of [
      renderMarkdownSync(source, { streaming: true }),
      await renderMarkdownAsync(source, { filePreview: true }),
    ]) {
      const root = document.createElement('div');
      root.innerHTML = html;
      const images = root.querySelectorAll('img');
      expect(Array.from(images, (img) => img.getAttribute('src'))).toEqual([
        'https://remote.example/photo.png',
        '/logo.png',
      ]);
      expect(images[0].alt).toBe('示例图');
      expect(images[0].title).toBe('说明');
      expect(images[0].getAttribute('referrerpolicy')).toBe('no-referrer');
      const range = document.createRange();
      range.selectNodeContents(root.querySelector('td')!);
      expect(extractAnchorFromRange(range, root, 'v1')).toMatchObject({
        valid: false, reason: 'non_selectable',
      });
      expect(buildSelectableTextModel(root).normalizedText).toBe('👋前后\n图\n甲乙');
    }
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
    expect(res.html).toContain('公式无法渲染，已显示源码');
    expect(res.html).toContain('图表无法渲染，已显示源码');
    expect(res.html).toContain('代码高亮失败，已显示原文（ts）');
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

    await renderMarkdownAsync('```ts\nconst a = 1;\n```', { theme: 'dark', codeHighlighter: spy });
    expect(spy).toHaveBeenCalledWith('const a = 1;', 'ts', 'dark', 'paper');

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
    expect(denseRes.html).not.toContain('单条回答公式过多');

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
    expect(cappedBlock.html).toContain('单条回答公式过多，已显示源码');
    expect(cappedBlock.html).toContain('curio-fallback-block');
  });

  it('preserves scoped Mermaid SVG styles while stripping unsafe CSS and non-Mermaid style tags', async () => {
    const md = ['```mermaid', 'flowchart LR', '  A --> B', '```'].join('\n');
    const mockSvg = [
      '<svg id="curio-mermaid-1" viewBox="0 0 200 80">',
      '<style>',
      '@import url("https://evil.test/leak.css");',
      '@keyframes dash{to{stroke-dashoffset:0;}}',
      'body { background: red; }',
      '#curio-mermaid-10 .node rect { fill: red; }',
      '#curio-mermaid-1 + div { display: none; }',
      '#curio-mermaid-1.flowchart ~ div { display: none; }',
      '#curio-mermaid-1 { font-size: 16px; fill: #ccc; }',
      '#curio-mermaid-1 .flowchart-link { stroke: lightgrey; fill: none; background: url(https://evil.test/bg.png); }',
      '#curio-mermaid-1 .node rect { fill: url(#curio-mermaid-1-gradient); stroke: #ccc; }',
      '#curio-mermaid-1 .escaped { background: u\\72l(https://evil.test/esc.png); }',
      '</style>',
      '<path class="flowchart-link" d="M0 0 L100 0" style="stroke-width: 1; background: url(https://evil.test/inline.png)"></path>',
      '</svg>',
    ].join('');

    const res = await renderMarkdownAsync(md, {
      theme: 'dark',
      mermaidRenderer: async () => mockSvg,
    });

    expect(res.fallbackCount).toBe(0);
    expect(res.html).toContain('<style>');
    expect(res.html).toContain('@keyframes dash{to{stroke-dashoffset:0}}');
    expect(res.html).toContain('#curio-mermaid-1{font-size:16px;fill:#ccc}');
    expect(res.html).toContain('#curio-mermaid-1 .flowchart-link{stroke:lightgrey;fill:none}');
    expect(res.html).toContain(
      '#curio-mermaid-1 .node rect{fill:url(#curio-mermaid-1-gradient);stroke:#ccc}',
    );
    expect(res.html).toContain('style="stroke-width:1"');
    expect(res.html).not.toContain('evil.test');
    expect(res.html).not.toContain('@import');
    expect(res.html).not.toContain('body{');
    expect(res.html).not.toContain('#curio-mermaid-10');
    expect(res.html).not.toContain('+ div');
    expect(res.html).not.toContain('display:none');

    // 非 Mermaid 容器内的 <style> 必须被移除
    const cleanedHtml = sanitizeRenderedHtml(
      '<p>正文</p><style>body{display:none}</style><svg id="other"><style>#other{fill:red}</style></svg>',
    );
    expect(cleanedHtml).toContain('<p>正文</p>');
    expect(cleanedHtml).not.toContain('<style');
    expect(cleanedHtml).not.toContain('display:none');

    // 独立 DOMPurify 实例不得污染全局单例（Mermaid 内部净化裸 SVG 时依赖全局 DOMPurify）
    const bareMermaidSvg = DOMPurify.sanitize(
      '<svg id="curio-mermaid-9"><style>#curio-mermaid-9{fill:#ccc;}</style><rect /></svg>',
      { USE_PROFILES: { svg: true } },
    );
    expect(bareMermaidSvg).toContain('<style>#curio-mermaid-9{fill:#ccc;}</style>');
  });

  it('按 Unicode 码点偏移在顶层 Markdown 块边界分段，不破坏代码块与公式且保持正文选区偏移一致', async () => {
    const first = '👋先分析目录结构。\n\n```ts\nconst x = 1;\n```';
    const second = '好的，暂不修改数据库。\n\n$$\na = 1\n\nb = 2\n$$\n\n继续整理测试。';
    const full = `${first}\n\n${second}`;
    const firstCpLen = Array.from(first).length;

    // 1. 落在代码块内部偏移时顺延到该块结束后切分，不撕裂代码块
    const midCodeOffset = Array.from('👋先分析目录结构。\n\n```ts\nconst').length;
    const syncSplit = renderMarkdownSync(full, { splitOffsets: [midCodeOffset] });
    expect(syncSplit.segments).toHaveLength(2);
    expect(syncSplit.segments?.[0]).toContain('👋先分析目录结构。');
    expect(syncSplit.segments?.[0]).toContain('const x = 1;');
    expect(syncSplit.segments?.[1]).toContain('好的，暂不修改数据库。');
    expect(syncSplit.segments?.[1]).toContain('继续整理测试。');

    // 2. 落在多行 $$ 公式中间时顺延到公式结束后切分，同时验证异步高亮与选区偏移完全一致
    const midMathOffset = Array.from(`${first}\n\n好的，暂不修改数据库。\n\n$$\na = 1`).length;
    const asyncSplit = await renderMarkdownAsync(full, {
      splitOffsets: [firstCpLen, midMathOffset],
      codeHighlighter: async (code) =>
        `<div class="curio-code-block"><pre><code>${code}</code></pre></div>`,
    });
    expect(asyncSplit.segments).toHaveLength(3);
    expect(asyncSplit.segments?.[0]).toContain('const x = 1;');
    expect(asyncSplit.segments?.[1]).toContain('curio-math-block');
    expect(asyncSplit.segments?.[2]).toContain('继续整理测试。');

    const plainRoot = document.createElement('div');
    plainRoot.innerHTML = asyncSplit.html;
    const segmentedRoot = document.createElement('div');
    for (const seg of asyncSplit.segments ?? []) {
      const wrap = document.createElement('div');
      wrap.className = 'curio-prose';
      wrap.innerHTML = seg;
      segmentedRoot.appendChild(wrap);
      const bubble = document.createElement('div');
      bubble.setAttribute('data-non-selectable', 'true');
      bubble.textContent = '引导：先别改数据库';
      segmentedRoot.appendChild(bubble);
    }
    expect(buildSelectableTextModel(segmentedRoot).normalizedText).toBe(
      buildSelectableTextModel(plainRoot).normalizedText,
    );

    // 3. 尚未产生后续回复时（偏移位于末尾），引导位于已有回复之后
    const trailing = renderMarkdownSync(first, { splitOffsets: [firstCpLen] });
    expect(trailing.segments).toEqual([trailing.html, '']);
  });
});
