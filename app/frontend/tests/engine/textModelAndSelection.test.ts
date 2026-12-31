import { describe, expect, it } from 'vitest';
import {
  applyHighlightsToDom,
  renderMarkdownAsync,
  renderMarkdownSync,
  buildSelectableTextModel,
  codePointLength,
  codePointOffsetToUtf16Offset,
  extractAnchorFromRange,
  sliceByCodePoints,
  utf16OffsetToCodePointOffset,
} from '@/engine';

function createContainer(html: string): HTMLDivElement {
  const div = document.createElement('div');
  div.innerHTML = html;
  document.body.appendChild(div);
  return div;
}

describe('textModel & selection engine', () => {
  it('handles Chinese and Emoji (UTF-16 surrogate pairs) code point conversions accurately', () => {
    const sample = '理解🌱递归🚀原理';
    // UTF-16 length: 2 + 2(🌱) + 2 + 2(🚀) + 2 = 10
    expect(sample.length).toBe(10);
    // Unicode code point length: 8
    expect(codePointLength(sample)).toBe(8);

    expect(utf16OffsetToCodePointOffset(sample, 4)).toBe(3); // after "理解🌱"
    expect(codePointOffsetToUtf16Offset(sample, 3)).toBe(4);
    expect(sliceByCodePoints(sample, 3, 5)).toBe('递归');
    expect(sliceByCodePoints(sample, 2, 6)).toBe('🌱递归🚀');
  });

  it('extracts accurate [start, end) code point offsets across Chinese, Emoji, and inline styles', () => {
    const root = createContainer(
      '<p>学习 🌱 <strong>尾调用优化</strong> 与 <em>栈帧复用</em> 机制</p>',
    );
    const model = buildSelectableTextModel(root);
    expect(model.normalizedText).toBe('学习 🌱 尾调用优化 与 栈帧复用 机制');

    const strongText = root.querySelector('strong')!.firstChild as Text;
    const emText = root.querySelector('em')!.firstChild as Text;

    const range = document.createRange();
    range.setStart(strongText, 1); // "调用优化"
    range.setEnd(emText, 2); // "栈帧"

    const result = extractAnchorFromRange(range, root, 'v-test-1');
    expect(result.valid).toBe(true);
    if (!result.valid) return;

    expect(result.anchor.exact_text).toBe('调用优化 与 栈帧');
    expect(
      sliceByCodePoints(
        model.normalizedText,
        result.anchor.start_offset,
        result.anchor.end_offset,
      ),
    ).toBe('调用优化 与 栈帧');
    expect(result.anchor.prefix).toContain('🌱 尾');
    expect(result.anchor.suffix).toContain('复用');
    expect(result.anchor.normalization_version).toBe(1);

    root.remove();
  });

  it('normalizes block boundaries to a single LF for multi-line / cross-paragraph selections', () => {
    const root = createContainer('<p>第一段：概念说明</p><p>第二段：深入例子</p>');
    const model = buildSelectableTextModel(root);
    expect(model.normalizedText).toBe('第一段：概念说明\n第二段：深入例子');

    const p1Text = root.querySelectorAll('p')[0].firstChild as Text;
    const p2Text = root.querySelectorAll('p')[1].firstChild as Text;
    const range = document.createRange();
    range.setStart(p1Text, 4); // "概念说明"
    range.setEnd(p2Text, 3); // "第二段"

    const result = extractAnchorFromRange(range, root, 'v-multi');
    expect(result.valid).toBe(true);
    if (!result.valid) return;
    expect(result.anchor.exact_text).toBe('概念说明\n第二段');
    expect(
      sliceByCodePoints(
        model.normalizedText,
        result.anchor.start_offset,
        result.anchor.end_offset,
      ),
    ).toBe('概念说明\n第二段');

    root.remove();
  });

  it('rejects empty, whitespace-only, and cross-message selections', () => {
    const msg1 = createContainer('<p>消息一的正文   内容</p>');
    const msg2 = createContainer('<p>消息二的正文</p>');

    // Collapsed
    const collapsed = document.createRange();
    collapsed.setStart(msg1.querySelector('p')!.firstChild!, 1);
    collapsed.setEnd(msg1.querySelector('p')!.firstChild!, 1);
    const r1 = extractAnchorFromRange(collapsed, msg1, 'v1');
    expect(r1.valid).toBe(false);
    if (!r1.valid) expect(r1.reason).toBe('empty');

    // Whitespace only
    const wsRange = document.createRange();
    wsRange.setStart(msg1.querySelector('p')!.firstChild!, 6);
    wsRange.setEnd(msg1.querySelector('p')!.firstChild!, 9);
    const r2 = extractAnchorFromRange(wsRange, msg1, 'v1');
    expect(r2.valid).toBe(false);
    if (!r2.valid) expect(r2.reason).toBe('empty');

    // Cross message
    const crossRange = document.createRange();
    crossRange.setStart(msg1.querySelector('p')!.firstChild!, 0);
    crossRange.setEnd(msg2.querySelector('p')!.firstChild!, 3);
    const r3 = extractAnchorFromRange(crossRange, msg1, 'v1');
    expect(r3.valid).toBe(false);
    if (!r3.valid) expect(r3.reason).toBe('cross_message');

    msg1.remove();
    msg2.remove();
  });

  it('respects explicitly disabled legacy regions', () => {
    const root = createContainer(
      [
        '<p>前置普通文本</p>',
        '<div class="curio-code-block" data-non-selectable="true"><pre><code>const x = 1;</code></pre></div>',
        '<p>中间普通文本 <span class="curio-math-inline" data-non-selectable="true">E=mc^2</span> 尾部文本</p>',
        '<div class="curio-mermaid-block" data-non-selectable="true"><svg><text>A->B</text></svg></div>',
      ].join(''),
    );

    // 1. Inside code block
    const codeText = root.querySelector('code')!.firstChild as Text;
    const codeRange = document.createRange();
    codeRange.setStart(codeText, 0);
    codeRange.setEnd(codeText, 5);
    const rCode = extractAnchorFromRange(codeRange, root, 'v1');
    expect(rCode.valid).toBe(false);
    if (!rCode.valid) expect(rCode.reason).toBe('non_selectable');

    // 2. Crossing inline math formula
    const p2 = root.querySelectorAll('p')[1];
    const mathCrossRange = document.createRange();
    mathCrossRange.setStart(p2.firstChild!, 0);
    mathCrossRange.setEnd(p2.lastChild!, 3);
    const rMath = extractAnchorFromRange(mathCrossRange, root, 'v1');
    expect(rMath.valid).toBe(false);
    if (!rMath.valid) expect(rMath.reason).toBe('non_selectable');

    // 3. Crossing fenced code block between two paragraphs
    const p1 = root.querySelectorAll('p')[0];
    const crossCodeRange = document.createRange();
    crossCodeRange.setStart(p1.firstChild!, 0);
    crossCodeRange.setEnd(p2.firstChild!, 2);
    const rCrossCode = extractAnchorFromRange(crossCodeRange, root, 'v1');
    expect(rCrossCode.valid).toBe(false);
    if (!rCrossCode.valid) expect(rCrossCode.reason).toBe('non_selectable');

    root.remove();
  });

  it('keeps v1 offsets and source selections stable across Shiki, KaTeX and SVG rendering', async () => {
    const md = '前🌱$x^2$后\n\n```ts\nlet a = 1;\nfoo()\n```\n\n```mermaid\ngraph TD\nA-->B\n```\n\n末';
    const expected = '前🌱后\n末\nx^2\nlet a = 1;\nfoo()\ngraph TD\nA-->B';
    const root = createContainer(renderMarkdownSync(md).html);
    expect(buildSelectableTextModel(root).normalizedText).toBe(expected);
    root.innerHTML = (await renderMarkdownAsync(md, {
      mermaidRenderer: async () => '<svg><text>label</text></svg>',
    })).html;
    expect(buildSelectableTextModel(root).normalizedText).toBe(expected);
    const range = document.createRange();
    for (const [selector, quote] of [
      ['.curio-math-inline .curio-visual', 'x^2'],
      ['.curio-mermaid-block text', 'graph TD\nA-->B'],
      ['.curio-code-block .line:last-child', 'foo()'],
    ]) {
      range.selectNodeContents(root.querySelector(selector)!);
      const result = extractAnchorFromRange(range, root, 'v');
      if (!result.valid) throw new Error(`Selection rejected for ${selector}: ${result.reason}`);
      expect(result.anchor.exact_text).toBe(quote);
      expect(result.anchor.start_offset).toBe(Array.from(expected.slice(0, expected.indexOf(quote))).length);
      const report = applyHighlightsToDom(root, [{
        ...result.anchor, id: 'a', child_branch_id: 'b', child_branch_title: '解释', created_at: '',
      }], { flashAnchorId: 'a' });
      expect(report.flashElement?.closest('[hidden]')).toBeNull();
      expect(buildSelectableTextModel(root).normalizedText).toBe(expected);
    }
    const source = root.querySelector('.curio-mermaid-block .curio-source')!.firstChild!;
    range.setStart(source, 9);
    range.setEnd(source, 14);
    expect(extractAnchorFromRange(range, root, 'v')).toMatchObject({ anchor: { exact_text: 'A-->B' } });
    const partial = extractAnchorFromRange(range, root, 'v');
    if (!partial.valid) throw new Error(`Partial Mermaid source selection rejected: ${partial.reason}`);
    const jump = applyHighlightsToDom(root, [{
      ...partial.anchor, id: 'p', child_branch_id: 'b', child_branch_title: '局部', created_at: '',
    }], { flashAnchorId: 'p' });
    expect(jump.flashElement?.textContent).toBe('A-->B');
    expect(jump.flashElement?.closest('[hidden]')).toBeNull();
    range.selectNodeContents(root.querySelector('.curio-mermaid-block .curio-source')!);
    range.setStart(root.querySelector('p')!.firstChild!, 0);
    expect(extractAnchorFromRange(range, root, 'v')).toMatchObject({ reason: 'non_selectable' });
    root.remove();
  });

  it('preserves exact fallback source, indentation, repeated text and Unicode', () => {
    const md = '甲 $x$ 乙 $x$ 丙\n\n```py\n  🌱x\n\n  🌱x\n```';
    const root = createContainer(renderMarkdownSync(md, { maxCodeBlocks: 0, maxMathBlocks: 0 }).html);
    const model = buildSelectableTextModel(root);
    expect(model.normalizedText).toBe('甲  乙  丙\nx\nx\n  🌱x\n\n  🌱x');
    const range = document.createRange();
    range.selectNodeContents(root.querySelectorAll('code')[1]);
    expect(extractAnchorFromRange(range, root, 'v')).toMatchObject({ anchor: { start_offset: 10, exact_text: 'x' } });
    root.remove();
  });
});
