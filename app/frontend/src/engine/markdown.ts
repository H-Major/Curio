/**
 * 纯 TypeScript 富文本渲染引擎
 * 集成 markdown-it + KaTeX + Shiki + Mermaid + DOMPurify
 * 约束：
 * - 零 Vue / Pinia 依赖
 * - markdown-it 禁用原生 HTML (html: false)
 * - 链接协议仅允许 http: / https: / mailto:，强制 target="_blank" rel="noopener noreferrer"
 * - 禁止自动加载远程图片，降级为安全占位标签
 * - 配置代码块/公式/图表渲染上限，单块失败降级为源码块不阻断整条消息
 * - 不可选区域（代码块、公式、图表、降级块）标注 data-non-selectable="true"
 */

import DOMPurify from 'dompurify';
import katex from 'katex';
import MarkdownIt from 'markdown-it';
import type { HighlighterCore } from 'shiki/core';
import { parseAttachmentCitationHref } from './attachmentRules';

export interface RenderMarkdownOptions {
  theme?: 'light' | 'dark';
  streaming?: boolean;
  maxCodeBlocks?: number;
  maxMathBlocks?: number;
  maxMermaidBlocks?: number;
  /** 仅测试注入：覆盖 Mermaid 渲染函数以便测试单块降级 */
  mermaidRenderer?: (code: string, theme: 'light' | 'dark') => Promise<string>;
  /** 仅测试注入：覆盖 Shiki 高亮函数以便测试同步或失败降级 */
  codeHighlighter?: (code: string, lang: string, theme: 'light' | 'dark') => Promise<string>;
}

export interface RenderedMarkdownResult {
  html: string;
  hasAsyncBlocks: boolean;
  fallbackCount: number;
}

interface ExtractedBlock {
  token: string;
  kind: 'math-block' | 'math-inline' | 'code' | 'mermaid';
  raw: string;
  lang?: string;
}

const DEFAULT_MAX_CODE_BLOCKS = 40;
const DEFAULT_MAX_MATH_BLOCKS = 80;
const DEFAULT_MAX_MERMAID_BLOCKS = 12;

const ALLOWED_LINK_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);

let shikiPromise: Promise<HighlighterCore> | null = null;
let mermaidInitializedTheme: 'light' | 'dark' | null = null;
let mermaidRenderCounter = 0;

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function isSafeHref(href: string): boolean {
  const trimmed = href.trim();
  if (!trimmed) return false;
  if (trimmed.startsWith('#')) return true;
  try {
    const parsed = new URL(trimmed, 'http://localhost');
    if (trimmed.startsWith('/') && !trimmed.startsWith('//')) {
      return false;
    }
    return ALLOWED_LINK_PROTOCOLS.has(parsed.protocol);
  } catch {
    return false;
  }
}

function createMarkdownParser(): MarkdownIt {
  const md = new MarkdownIt({
    html: false,
    breaks: false,
    linkify: true,
    typographer: false,
  });

  // 限制链接协议并隔离外链窗口
  const defaultLinkOpen =
    md.renderer.rules.link_open ??
    ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));

  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    const href = token.attrGet('href') ?? '';
    if (href.trim().startsWith('#ct-file/')) {
      const parsed = parseAttachmentCitationHref(href);
      if (parsed) {
        token.attrSet('href', href.trim());
        token.attrSet('data-ct-file-href', href.trim());
        token.attrSet('data-ct-file-id', parsed.attachmentId);
        token.attrJoin('class', 'curio-file-citation');
      } else {
        token.attrSet('href', '#invalid-ct-file');
        token.attrSet('data-invalid-citation', 'true');
      }
      return defaultLinkOpen(tokens, idx, options, env, self);
    }
    if (!isSafeHref(href)) {
      token.attrSet('href', '#blocked-link');
      token.attrSet('data-blocked-link', 'true');
    } else if (!href.trim().startsWith('#')) {
      token.attrSet('target', '_blank');
      token.attrSet('rel', 'noopener noreferrer');
    }
    return defaultLinkOpen(tokens, idx, options, env, self);
  };

  // 默认禁止自动加载远程图片资源
  md.renderer.rules.image = (tokens, idx) => {
    const token = tokens[idx];
    const alt = escapeHtml(token.content || token.attrGet('alt') || '远程图片');
    return `<span class="curio-blocked-image" data-non-selectable="true">已阻止远程图片自动加载：${alt}</span>`;
  };

  return md;
}

const mdParser = createMarkdownParser();

function renderFallbackBlock(label: string, rawCode: string): string {
  return `<div class="curio-fallback-block" data-non-selectable="true"><div class="curio-fallback-label">${escapeHtml(label)}</div><pre><code>${escapeHtml(rawCode)}</code></pre></div>`;
}

function renderPlainCodeBlock(code: string, lang: string, label?: string): string {
  const displayLang = escapeHtml(label || lang || 'text');
  return `<div class="curio-code-block" data-non-selectable="true"><div class="curio-code-header"><span>${displayLang}</span></div><pre><code>${escapeHtml(code)}</code></pre></div>`;
}

function renderKatexSafely(expr: string, displayMode: boolean): { html: string; degraded: boolean } {
  try {
    const rendered = katex.renderToString(expr.trim(), {
      displayMode,
      throwOnError: true,
      strict: 'warn',
      trust: false,
      maxSize: 20,
      maxExpand: 200,
    });
    if (displayMode) {
      return {
        html: `<div class="curio-math-block" data-non-selectable="true">${rendered}</div>`,
        degraded: false,
      };
    }
    return {
      html: `<span class="curio-math-inline" data-non-selectable="true">${rendered}</span>`,
      degraded: false,
    };
  } catch {
    if (displayMode) {
      return {
        html: renderFallbackBlock('数学公式渲染降级（源码）', `$$\n${expr.trim()}\n$$`),
        degraded: true,
      };
    }
    return {
      html: `<span class="curio-fallback-block" style="display:inline;padding:0.08rem 0.35rem;margin:0;" data-non-selectable="true"><code>$${escapeHtml(expr)}$</code></span>`,
      degraded: true,
    };
  }
}

const LANG_ALIASES: Record<string, string> = {
  ts: 'typescript',
  tsx: 'typescript',
  js: 'javascript',
  jsx: 'javascript',
  py: 'python',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  yml: 'yaml',
  md: 'markdown',
};

async function getShikiHighlighter(): Promise<HighlighterCore> {
  if (!shikiPromise) {
    shikiPromise = Promise.all([
      import('shiki/core'),
      import('shiki/engine/javascript'),
      import('shiki/themes/github-light.mjs'),
      import('shiki/themes/github-dark.mjs'),
      import('shiki/langs/typescript.mjs'),
      import('shiki/langs/javascript.mjs'),
      import('shiki/langs/python.mjs'),
      import('shiki/langs/bash.mjs'),
      import('shiki/langs/json.mjs'),
      import('shiki/langs/html.mjs'),
      import('shiki/langs/css.mjs'),
      import('shiki/langs/sql.mjs'),
      import('shiki/langs/rust.mjs'),
      import('shiki/langs/go.mjs'),
      import('shiki/langs/yaml.mjs'),
      import('shiki/langs/markdown.mjs'),
    ]).then(([core, engine, light, dark, ...langs]) =>
      core.createHighlighterCore({
        themes: [light.default, dark.default],
        langs: langs.map((l) => l.default),
        engine: engine.createJavaScriptRegexEngine(),
      }),
    );
  }
  return shikiPromise;
}

async function highlightCodeWithShiki(
  code: string,
  lang: string,
  theme: 'light' | 'dark',
): Promise<string> {
  const normalizedLang = LANG_ALIASES[lang.toLowerCase()] ?? lang.toLowerCase();
  const highlighter = await getShikiHighlighter();
  const loaded = highlighter.getLoadedLanguages();
  const effectiveLang = loaded.includes(normalizedLang) ? normalizedLang : 'text';
  const highlighted = highlighter.codeToHtml(code, {
    lang: effectiveLang,
    theme: theme === 'dark' ? 'github-dark' : 'github-light',
  });
  return `<div class="curio-code-block" data-non-selectable="true"><div class="curio-code-header"><span>${escapeHtml(lang || 'text')}</span></div>${highlighted}</div>`;
}

async function renderMermaidDiagram(code: string, theme: 'light' | 'dark'): Promise<string> {
  if (typeof document === 'undefined' || typeof SVGElement === 'undefined') {
    throw new Error('Mermaid requires browser SVG environment');
  }
  const mermaidModule = await import('mermaid');
  const mermaid = mermaidModule.default;
  if (mermaidInitializedTheme !== theme) {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      theme: theme === 'dark' ? 'dark' : 'neutral',
      suppressErrorRendering: true,
    });
    mermaidInitializedTheme = theme;
  }
  mermaidRenderCounter += 1;
  const renderId = `curio-mermaid-${mermaidRenderCounter}`;
  const { svg } = await mermaid.render(renderId, code.trim());
  return `<div class="curio-mermaid-block" data-non-selectable="true">${svg}</div>`;
}

/**
 * 提取完整的 fenced code / mermaid / display math / inline math 块，
 * 流式输出时忽略尾部尚未闭合的块，保证其余内容完整渲染。
 */
function extractSpecialBlocks(
  rawMarkdown: string,
  streaming: boolean,
): { preprocessed: string; blocks: ExtractedBlock[] } {
  const normalized = rawMarkdown.replace(/\r\n?/g, '\n');
  const blocks: ExtractedBlock[] = [];
  let counter = 0;

  const makeToken = (prefix: string) => `CURIOBLOCKTOKEN${prefix}${counter++}ENDTOKEN`;

  // 1. 先提取完整闭合的 fenced code blocks (含 mermaid)
  const fenceRegex = /```([a-zA-Z0-9_-]*)[ \t]*\n([\s\S]*?)```/g;
  let working = normalized.replace(fenceRegex, (_match, rawLang: string, body: string) => {
    const lang = (rawLang || '').trim().toLowerCase();
    const token = makeToken('CODE');
    blocks.push({
      token,
      kind: lang === 'mermaid' ? 'mermaid' : 'code',
      raw: body.replace(/\n$/, ''),
      lang,
    });
    return `\n\n${token}\n\n`;
  });

  // 如果流式模式存在末尾未闭合的 ``` 块，先保持纯源码展示，不触发完整高亮/图表
  let unclosedFenceTail = '';
  if (streaming) {
    const unclosedIdx = working.indexOf('```');
    if (unclosedIdx >= 0) {
      unclosedFenceTail = working.slice(unclosedIdx);
      working = working.slice(0, unclosedIdx);
    }
  }

  // 2. 保护行内反引号代码，避免误解析其中的 $ 符号
  const inlineCodeStash: Array<{ token: string; raw: string }> = [];
  working = working.replace(/`([^`\n]+)`/g, (match) => {
    const token = makeToken('ICODE');
    inlineCodeStash.push({ token, raw: match });
    return token;
  });

  // 3. 提取块级数学公式 $$...$$
  working = working.replace(/\$\$([\s\S]+?)\$\$/g, (_match, expr: string) => {
    const token = makeToken('DMATH');
    blocks.push({
      token,
      kind: 'math-block',
      raw: expr,
    });
    return `\n\n${token}\n\n`;
  });

  // 4. 提取行内数学公式 $...$（非首尾空格、不跨行）
  working = working.replace(
    /(^|[^\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)/g,
    (_match, lead: string, expr: string) => {
      const token = makeToken('IMATH');
      blocks.push({
        token,
        kind: 'math-inline',
        raw: expr,
      });
      return `${lead}${token}`;
    },
  );

  // 5. 还原行内代码
  for (const stash of inlineCodeStash) {
    working = working.replace(stash.token, stash.raw);
  }

  // 6. 流式未闭合代码块作为源码块追加
  if (unclosedFenceTail) {
    const firstNewline = unclosedFenceTail.indexOf('\n');
    const lang = firstNewline > 3 ? unclosedFenceTail.slice(3, firstNewline).trim() : '';
    const codeBody = firstNewline >= 0 ? unclosedFenceTail.slice(firstNewline + 1) : '';
    const token = makeToken('STREAMCODE');
    blocks.push({
      token,
      kind: 'code',
      raw: codeBody,
      lang: lang || 'streaming',
    });
    working = `${working}\n\n${token}\n\n`;
  }

  return { preprocessed: working, blocks };
}

let domPurifyHooked = false;

function ensureDomPurifyHooks(): void {
  if (domPurifyHooked) return;
  domPurifyHooked = true;
  DOMPurify.addHook('afterSanitizeAttributes', (node) => {
    if (node.tagName === 'A') {
      const href = node.getAttribute('href') ?? '';
      if (href.trim().startsWith('#ct-file/')) {
        const parsed = parseAttachmentCitationHref(href);
        if (parsed) {
          node.setAttribute('data-ct-file-href', href.trim());
          node.setAttribute('data-ct-file-id', parsed.attachmentId);
          node.removeAttribute('target');
          node.removeAttribute('rel');
        } else {
          node.removeAttribute('href');
          node.removeAttribute('data-ct-file-href');
          node.removeAttribute('data-ct-file-id');
          node.setAttribute('data-invalid-citation', 'true');
        }
        return;
      }
      if (node.getAttribute('data-invalid-citation') === 'true') {
        node.removeAttribute('href');
        node.removeAttribute('target');
        node.removeAttribute('rel');
        return;
      }
      if (!isSafeHref(href)) {
        node.removeAttribute('href');
        node.setAttribute('data-blocked-link', 'true');
      } else if (!href.startsWith('#')) {
        node.setAttribute('target', '_blank');
        node.setAttribute('rel', 'noopener noreferrer');
      }
    }
  });
}

export function sanitizeRenderedHtml(dirtyHtml: string): string {
  ensureDomPurifyHooks();
  return DOMPurify.sanitize(dirtyHtml, {
    USE_PROFILES: { html: true, svg: true, svgFilters: true, mathMl: true },
    FORBID_TAGS: ['script', 'iframe', 'object', 'embed', 'img', 'form', 'input', 'style'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'onfocus'],
    ADD_ATTR: [
      'target',
      'rel',
      'data-non-selectable',
      'data-blocked-link',
      'data-ct-file-href',
      'data-ct-file-id',
      'data-invalid-citation',
      'aria-hidden',
      'focusable',
      'viewBox',
      'xmlns',
      'role',
    ],
  });
}

function replaceBlockToken(html: string, token: string, replacement: string, isBlock: boolean): string {
  if (isBlock) {
    const wrapped = `<p>${token}</p>`;
    if (html.includes(wrapped)) {
      return html.replace(wrapped, replacement);
    }
  }
  return html.replace(token, replacement);
}

/**
 * 同步渲染：立即完成 markdown-it + KaTeX + DOMPurify，代码块/Mermaid 先呈现源码占位（极速无卡顿）
 */
export function renderMarkdownSync(
  rawMarkdown: string,
  options: RenderMarkdownOptions = {},
): RenderedMarkdownResult {
  const streaming = options.streaming ?? false;
  const maxCode = options.maxCodeBlocks ?? DEFAULT_MAX_CODE_BLOCKS;
  const maxMath = options.maxMathBlocks ?? DEFAULT_MAX_MATH_BLOCKS;
  const maxMermaid = options.maxMermaidBlocks ?? DEFAULT_MAX_MERMAID_BLOCKS;

  const { preprocessed, blocks } = extractSpecialBlocks(rawMarkdown, streaming);
  let html = mdParser.render(preprocessed);

  let codeCount = 0;
  let mathCount = 0;
  let mermaidCount = 0;
  let fallbackCount = 0;
  let hasAsyncBlocks = false;

  for (const block of blocks) {
    if (block.kind === 'math-block' || block.kind === 'math-inline') {
      mathCount += 1;
      const isDisplay = block.kind === 'math-block';
      if (mathCount > maxMath) {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('公式数量超出单条上限（源码）', block.raw),
          isDisplay,
        );
      } else {
        const res = renderKatexSafely(block.raw, isDisplay);
        if (res.degraded) fallbackCount += 1;
        html = replaceBlockToken(html, block.token, res.html, isDisplay);
      }
      continue;
    }

    if (block.kind === 'mermaid') {
      mermaidCount += 1;
      if (mermaidCount > maxMermaid) {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('图表数量超出单条上限（Mermaid 源码）', block.raw),
          true,
        );
      } else {
        hasAsyncBlocks = !streaming;
        html = replaceBlockToken(
          html,
          block.token,
          renderPlainCodeBlock(block.raw, 'mermaid', streaming ? 'mermaid（生成中）' : 'mermaid'),
          true,
        );
      }
      continue;
    }

    // code block
    codeCount += 1;
    if (codeCount > maxCode) {
      fallbackCount += 1;
      html = replaceBlockToken(
        html,
        block.token,
        renderFallbackBlock('代码块数量超出单条上限（源码）', block.raw),
        true,
      );
    } else {
      if (!streaming && block.lang !== 'streaming') {
        hasAsyncBlocks = true;
      }
      html = replaceBlockToken(
        html,
        block.token,
        renderPlainCodeBlock(block.raw, block.lang ?? ''),
        true,
      );
    }
  }

  return {
    html: sanitizeRenderedHtml(html),
    hasAsyncBlocks,
    fallbackCount,
  };
}

/**
 * 异步完整渲染：执行 Shiki 代码高亮与 Mermaid 严格模式图表渲染，单块失败时优雅降级为源码块
 */
export async function renderMarkdownAsync(
  rawMarkdown: string,
  options: RenderMarkdownOptions = {},
): Promise<RenderedMarkdownResult> {
  const theme = options.theme ?? 'light';
  const streaming = options.streaming ?? false;
  const maxCode = options.maxCodeBlocks ?? DEFAULT_MAX_CODE_BLOCKS;
  const maxMath = options.maxMathBlocks ?? DEFAULT_MAX_MATH_BLOCKS;
  const maxMermaid = options.maxMermaidBlocks ?? DEFAULT_MAX_MERMAID_BLOCKS;

  const { preprocessed, blocks } = extractSpecialBlocks(rawMarkdown, streaming);
  let html = mdParser.render(preprocessed);

  let codeCount = 0;
  let mathCount = 0;
  let mermaidCount = 0;
  let fallbackCount = 0;

  for (const block of blocks) {
    if (block.kind === 'math-block' || block.kind === 'math-inline') {
      mathCount += 1;
      const isDisplay = block.kind === 'math-block';
      if (mathCount > maxMath) {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('公式数量超出单条上限（源码）', block.raw),
          isDisplay,
        );
      } else {
        const res = renderKatexSafely(block.raw, isDisplay);
        if (res.degraded) fallbackCount += 1;
        html = replaceBlockToken(html, block.token, res.html, isDisplay);
      }
      continue;
    }

    if (block.kind === 'mermaid') {
      mermaidCount += 1;
      if (mermaidCount > maxMermaid) {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('图表数量超出单条上限（Mermaid 源码）', block.raw),
          true,
        );
        continue;
      }
      if (streaming) {
        html = replaceBlockToken(
          html,
          block.token,
          renderPlainCodeBlock(block.raw, 'mermaid', 'mermaid（生成中）'),
          true,
        );
        continue;
      }
      try {
        const renderer = options.mermaidRenderer ?? renderMermaidDiagram;
        const svgBlock = await renderer(block.raw, theme);
        html = replaceBlockToken(html, block.token, svgBlock, true);
      } catch {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('图表渲染降级（Mermaid 源码）', block.raw),
          true,
        );
      }
      continue;
    }

    // code block
    codeCount += 1;
    if (codeCount > maxCode) {
      fallbackCount += 1;
      html = replaceBlockToken(
        html,
        block.token,
        renderFallbackBlock('代码块数量超出单条上限（源码）', block.raw),
        true,
      );
      continue;
    }
    if (streaming || block.lang === 'streaming') {
      html = replaceBlockToken(
        html,
        block.token,
        renderPlainCodeBlock(block.raw, block.lang === 'streaming' ? 'text' : block.lang ?? ''),
        true,
      );
      continue;
    }
    try {
      const highlighter = options.codeHighlighter ?? highlightCodeWithShiki;
      const highlighted = await highlighter(block.raw, block.lang ?? '', theme);
      html = replaceBlockToken(html, block.token, highlighted, true);
    } catch {
      fallbackCount += 1;
      html = replaceBlockToken(
        html,
        block.token,
        renderFallbackBlock(`代码高亮降级（${block.lang || 'text'} 源码）`, block.raw),
        true,
      );
    }
  }

  return {
    html: sanitizeRenderedHtml(html),
    hasAsyncBlocks: false,
    fallbackCount,
  };
}
