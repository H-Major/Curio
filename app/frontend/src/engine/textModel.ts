/**
 * 纯 TypeScript 规范化文本与 UTF-16 <-> Unicode 码点换算引擎
 * 不依赖 Vue / Pinia，严格遵守 normalization_version = 1 规则：
 * - 统一换行符为 LF (\n)
 * - 块级元素间以单个换行分隔
 * - 普通正文偏移不变，代码、公式和图表源码按 DOM 顺序追加为独立区间
 * - 左闭右开 Unicode 码点区间 [start, end)
 */

import { renderMarkdownSync, stripMathBlocksForPlainText } from './markdown';

export const NORMALIZATION_VERSION = 1;

export interface CodePointTextEntry {
  node: Text;
  /** 该 Text 节点起始在规范化纯文本中的 Unicode 码点偏移 */
  cpStart: number;
  /** 该 Text 节点结束在规范化纯文本中的 Unicode 码点偏移 */
  cpEnd: number;
  /** 每个码点在原始 Text.data 中对应的 UTF-16 起始索引数组，长度为 (cpEnd - cpStart + 1) */
  cpToUtf16: number[];
}

export interface SelectableTextModel {
  normalizedText: string;
  codePoints: string[];
  entries: CodePointTextEntry[];
}

export const REGION_SELECTOR =
  'pre, .curio-math-inline, .curio-math-block, .curio-mermaid-block, .curio-fallback-inline';

export const NON_SELECTABLE_SELECTOR =
  '[data-non-selectable="true"], .curio-code-header, .curio-fallback-label, .curio-anchor-badge, .curio-source-toggle';

const BLOCK_TAG_NAMES = new Set([
  'ADDRESS',
  'ARTICLE',
  'ASIDE',
  'BLOCKQUOTE',
  'DD',
  'DIV',
  'DL',
  'DT',
  'FIGCAPTION',
  'FIGURE',
  'FOOTER',
  'H1',
  'H2',
  'H3',
  'H4',
  'H5',
  'H6',
  'HEADER',
  'HR',
  'LI',
  'MAIN',
  'NAV',
  'OL',
  'P',
  'SECTION',
  'TABLE',
  'TBODY',
  'TD',
  'TH',
  'THEAD',
  'TR',
  'UL',
]);

/**
 * 统计字符串的 Unicode 码点长度（正确处理 Emoji 与代理对）
 */
export function codePointLength(str: string): number {
  let count = 0;
  for (let i = 0; i < str.length; i++) {
    const code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        i++;
      }
    }
    count++;
  }
  return count;
}

/**
 * 按 Unicode 码点切片 [start, end)
 */
export function sliceByCodePoints(str: string, start: number, end?: number): string {
  const cps = Array.from(str);
  return cps.slice(start, end).join('');
}

/**
 * 将字符串内 UTF-16 偏移量转换为 Unicode 码点偏移量
 */
export function utf16OffsetToCodePointOffset(str: string, utf16Offset: number): number {
  const clamped = Math.max(0, Math.min(utf16Offset, str.length));
  let cp = 0;
  for (let i = 0; i < clamped; ) {
    const code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        i += 2;
        cp++;
        continue;
      }
    }
    i++;
    cp++;
  }
  return cp;
}

/**
 * 将字符串内 Unicode 码点偏移量转换为 UTF-16 偏移量
 */
export function codePointOffsetToUtf16Offset(str: string, cpOffset: number): number {
  if (cpOffset <= 0) return 0;
  let cp = 0;
  let i = 0;
  while (i < str.length && cp < cpOffset) {
    const code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        i += 2;
        cp++;
        continue;
      }
    }
    i++;
    cp++;
  }
  return i;
}

/**
 * 规范化换行符为 LF
 */
export function normalizeLineEndings(text: string): string {
  return text.replace(/\r\n?/g, '\n');
}

/**
 * 判断 DOM 节点是否位于不可选区（语言栏、角标等）内
 */
export function isInsideNonSelectable(node: Node | null, root: Element): boolean {
  let current: Node | null = node;
  while (current && current !== root) {
    if (current.nodeType === 1) {
      const el = current as Element;
      if (
        el.getAttribute('data-non-selectable') === 'true' ||
        el.matches(NON_SELECTABLE_SELECTOR)
      ) {
        return true;
      }
    }
    current = current.parentNode;
  }
  return false;
}

/**
 * 从渲染后的消息 DOM 容器构建可选纯文本模型及精确的 Text 节点 <-> Unicode 码点映射
 */
export function buildSelectableTextModel(root: Element): SelectableTextModel {
  const regions: Element[] = [];
  const pieces: string[] = [];
  const entries: CodePointTextEntry[] = [];
  let cpCursor = 0;
  let pendingBlockBreak = false;
  let hasContent = false;

  const pushSeparatorNewline = () => {
    if (hasContent && pieces.length > 0 && !pieces[pieces.length - 1].endsWith('\n')) {
      pieces.push('\n');
      cpCursor += 1;
    }
    pendingBlockBreak = false;
  };

  const visit = (node: Node) => {
    if (node.nodeType === 1) {
      const el = node as Element;
      if (
        el.getAttribute('data-non-selectable') === 'true' ||
        el.matches(NON_SELECTABLE_SELECTOR)
      ) {
        return;
      }

      if (el.matches(REGION_SELECTOR)) {
        regions.push(el.querySelector(':scope > .curio-source') ?? el);
        return;
      }
      // Skip the wrapper too, matching the original v1 paragraph boundaries.
      if (el.matches('.curio-code-block, .curio-fallback-block')) {
        const pre = el.querySelector('pre');
        if (pre) regions.push(pre);
        return;
      }

      if (el.tagName === 'BR') {
        if (hasContent) {
          pieces.push('\n');
          cpCursor += 1;
        }
        return;
      }

      const isBlock = BLOCK_TAG_NAMES.has(el.tagName);
      if (isBlock && hasContent) {
        pendingBlockBreak = true;
      }

      for (let child = el.firstChild; child; child = child.nextSibling) {
        visit(child);
      }

      if (isBlock && hasContent) {
        pendingBlockBreak = true;
      }
      return;
    }

    if (node.nodeType === 3) {
      const textNode = node as Text;
      const raw = textNode.data;
      if (!raw) return;

      // 忽略纯换行缩进的块间空白节点
      if (/^[\t\r\n ]+$/.test(raw) && raw.includes('\n')) {
        const parent = textNode.parentElement;
        if (!parent || BLOCK_TAG_NAMES.has(parent.tagName)) {
          return;
        }
      }

      const normalized = normalizeLineEndings(raw);
      if (normalized.length === 0) return;

      if (pendingBlockBreak) {
        pushSeparatorNewline();
      }

      const cpToUtf16: number[] = [];
      let cpCount = 0;
      // 注意：raw 可能包含 \r\n，对应到 normalized 的单个 \n
      let rawIdx = 0;
      for (let i = 0; i < normalized.length; ) {
        cpToUtf16.push(rawIdx);
        const code = normalized.charCodeAt(i);
        if (code === 0x0a && raw.charCodeAt(rawIdx) === 0x0d && raw.charCodeAt(rawIdx + 1) === 0x0a) {
          i += 1;
          rawIdx += 2;
        } else if (code >= 0xd800 && code <= 0xdbff && i + 1 < normalized.length) {
          const next = normalized.charCodeAt(i + 1);
          if (next >= 0xdc00 && next <= 0xdfff) {
            i += 2;
            rawIdx += 2;
          } else {
            i += 1;
            rawIdx += 1;
          }
        } else {
          i += 1;
          rawIdx += 1;
        }
        cpCount += 1;
      }
      cpToUtf16.push(raw.length);

      const cpStart = cpCursor;
      const cpEnd = cpStart + cpCount;
      entries.push({
        node: textNode,
        cpStart,
        cpEnd,
        cpToUtf16,
      });
      pieces.push(normalized);
      cpCursor = cpEnd;
      hasContent = true;
    }
  };

  visit(root);

  // Shiki splits lines and tokens into spans. Preserve every source newline,
  // including standalone whitespace nodes, without counting labels or badges.
  for (const region of regions) {
    const walker = root.ownerDocument.createTreeWalker(region, NodeFilter.SHOW_TEXT);
    let first = true;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.nodeValue || isInsideNonSelectable(node, region)) continue;
      if (first && cpCursor) {
        pieces.push('\n');
        cpCursor++;
      }
      first = false;
      pendingBlockBreak = false;
      visit(node);
    }
  }

  const normalizedText = pieces.join('');
  return {
    normalizedText,
    codePoints: Array.from(normalizedText),
    entries,
  };
}

/**
 * 纯字符串级（无 DOM 环境下，例如服务端或 Mock 侧）由 Markdown 文本提取规范化可选纯文本。
 * 去除 fenced code blocks、display math、inline math，保留普通段落与行内可见文字，块间以单个 LF 分隔。
 */
export function extractPlainTextFromMarkdown(markdown: string): string {
  const lf = normalizeLineEndings(markdown);
  // 移除不可选数学公式（$$...$$、$...$、\[...\]、\(...\) 与 [ ... ]）
  const withoutMath = stripMathBlocksForPlainText(lf);
  // 移除 fenced code blocks (含 mermaid)
  let text = withoutMath.replace(/```[\s\S]*?```/g, '');
  // 还原 markdown 链接 [label](url) -> label
  text = text.replace(/!\[[^\]]*\]\([^)]*\)/g, '');
  text = text.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1');
  // 去掉标题井号、引用符号、列表标记、粗体/斜体/删除线/行内代码反引号
  const lines = text
    .split('\n')
    .map((line) =>
      line
        .replace(/^\s{0,3}#{1,6}\s+/, '')
        .replace(/^\s*>\s?/, '')
        .replace(/^\s*[-*+]\s+/, '')
        .replace(/^\s*\d+\.\s+/, '')
        .replace(/(\*\*|__)(.*?)\1/g, '$2')
        .replace(/(\*|_)(.*?)\1/g, '$2')
        .replace(/~~(.*?)~~/g, '$1')
        .replace(/`([^`]+)`/g, '$1')
        .trim(),
    )
    .filter((line) => line.length > 0 && !/^[-*_]{3,}$/.test(line));

  return lines.join('\n');
}

/** Mock API uses the same sanitized DOM as the real selection engine. */
export function anchorTextFromMarkdown(raw: string): string {
  const root = document.createElement('div');
  root.innerHTML = renderMarkdownSync(raw).html;
  return buildSelectableTextModel(root).normalizedText;
}
