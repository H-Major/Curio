/**
 * 纯 TypeScript 富文本渲染引擎
 * 集成 markdown-it + KaTeX + Shiki + Mermaid + DOMPurify
 * 约束：
 * - 零 Vue / Pinia 依赖
 * - markdown-it 禁用原生 HTML (html: false)
 * - 链接协议仅允许 http: / https: / mailto:，强制 target="_blank" rel="noopener noreferrer"
 * - Markdown 图片由浏览器加载，替代文本不计入划词偏移
 * - 配置代码块/公式/图表渲染上限，单块失败降级为源码块不阻断整条消息
 * - 代码、公式、图表保留独立源码区，不使用 KaTeX / SVG 生成文本作为偏移
 */

import DOMPurify from 'dompurify';
import katex from 'katex';
import './math.css';
import MarkdownIt from 'markdown-it';
import type { HighlighterCore } from 'shiki/core';
import {
  DEFAULT_MARKDOWN_THEME,
  getMarkdownThemeOption,
  type MarkdownThemeId,
} from '@/lib/markdownTheme';
import { parseAttachmentCitationHref } from './attachmentRules';
import { indexMarkdownTasks } from './markdownTasks';

export interface RenderMarkdownOptions {
  theme?: 'light' | 'dark';
  markdownTheme?: MarkdownThemeId;
  streaming?: boolean;
  /** 工作目录文件只允许外部链接，任务位置留给预览组件挂载复选框。 */
  filePreview?: boolean;
  /** 按 Unicode 码点偏移在顶层 Markdown 块边界分段，用于回答内穿插引导消息。 */
  splitOffsets?: readonly number[];
  maxCodeBlocks?: number;
  maxMathBlocks?: number;
  maxMermaidBlocks?: number;
  /** 仅测试注入：覆盖 Mermaid 渲染函数以便测试单块降级 */
  mermaidRenderer?: (code: string, theme: 'light' | 'dark') => Promise<string>;
  /** 仅测试注入：覆盖 Shiki 高亮函数以便测试同步或失败降级 */
  codeHighlighter?: (
    code: string,
    lang: string,
    theme: 'light' | 'dark',
    markdownTheme?: MarkdownThemeId,
  ) => Promise<string>;
}

export interface RenderedMarkdownResult {
  html: string;
  segments?: string[];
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
const DEFAULT_MAX_MATH_BLOCKS = 500;
const DEFAULT_MAX_MERMAID_BLOCKS = 12;

const ALLOWED_LINK_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);

let shikiPromise: Promise<HighlighterCore> | null = null;
let mermaidInitializedTheme: 'light' | 'dark' | null = null;
let mermaidRenderCounter = 0;
let mermaidRenderQueue: Promise<unknown> = Promise.resolve();

const MERMAID_SVG_ID_RE = /^curio-mermaid-\d+$/;
const CSS_PROP_NAME_RE = /^(?:--|-?[a-zA-Z])[a-zA-Z0-9-]*$/;
const CSS_KEYFRAME_NAME_RE = /^[a-zA-Z0-9_-]+$/;
const CSS_KEYFRAME_STOP_RE = /^(?:from|to|\d+(?:\.\d+)?%)$/i;
const CSS_SAFE_FRAGMENT_URL_RE = /^#[a-zA-Z0-9_.:-]+$/;
const FORBIDDEN_CSS_PROPS = new Set(['behavior', '-moz-binding']);
const DANGEROUS_CSS_VALUE_RE =
  /(?:@import|expression\s*\(|javascript:|vbscript:|image-set\s*\(|cross-fade\s*\()/i;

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
    // Relative paths would navigate into the current conversation's route.
    const parsed = new URL(trimmed.startsWith('//') ? 'https:' + trimmed : trimmed);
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

  // 正常链接规则优先。仅处理流式末尾已经明确是链接、地址还没写完的情况。
  // 在行内解析阶段处理，避免改写原文、分段偏移、代码和转义方括号。
  md.inline.ruler.after('link', 'stream_link_label', (state, silent) => {
    const { src, pos, posMax } = state;
    if (silent || !state.env.streamSource || src[pos] !== '[' || src[pos - 1] === '!') return false;
    const end = md.helpers.parseLinkLabel(state, pos, true);
    if (end <= pos + 1 || src[end + 1] !== '(' || posMax !== src.length) return false;
    const partial = src.slice(end + 2);
    if (
      !/^(?:https?:\/\/|mailto:|#ct-file\/|outputs\/)\S*$/i.test(partial) ||
      !state.env.streamSource.endsWith(src.slice(pos))
    ) return false;
    // 地址本身可能含括号。已经出现最外层右括号的无效语法要按原文显示。
    let depth = 0;
    for (let i = 0; i < partial.length; i++) {
      if (partial[i] === '\\') i++;
      else if (partial[i] === '(') depth++;
      else if (partial[i] === ')' && --depth < 0) return false;
    }
    // 让 markdown-it 按纯文本转义，预览标签本身也不自动转成可点击的 URL。
    state.push('text_special', '', 0).content = src.slice(pos + 1, end);
    state.pos = posMax;
    return true;
  });

  // 限制链接协议并隔离外链窗口
  const defaultLinkOpen =
    md.renderer.rules.link_open ??
    ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));

  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    const href = token.attrGet('href') ?? '';
    if (env.filePreview && !/^(?:https?:\/\/|mailto:)/i.test(href)) {
      // 工作目录相对路径、会话附件和路由片段不能当成应用内地址打开。
      token.attrs = token.attrs?.filter(([name]) => name !== 'href') ?? null;
      return defaultLinkOpen(tokens, idx, options, env, self);
    }
    // A short filename can only resolve to a verified file on this answer.
    const filename = /^(?:\.\/)?([^/\\:#?]+\.[a-zA-Z0-9]+)$/.exec(href)?.[1];
    if (href.startsWith('outputs/') || filename) {
      token.attrSet('href', '#ct-output/' + (filename ?? href.slice(8)));
      return defaultLinkOpen(tokens, idx, options, env, self);
    }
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

  const renderImage = md.renderer.rules.image!;
  md.renderer.rules.image = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    // 回答成品使用当前版本的附件接口，不能把虚拟目录当作网页相对路径。
    const src = token.attrGet('src') ?? '';
    if (!env.filePreview && src.startsWith('outputs/')) {
      token.attrs = token.attrs?.filter(([name]) => name !== 'src') ?? null;
      try {
        token.attrSet('data-ct-output', decodeURIComponent(src.slice(8)));
      } catch {
        // 无效文件名保留图片的替代文本。
      }
    }
    token.attrSet('data-non-selectable', 'true');
    token.attrSet('loading', 'lazy');
    token.attrSet('referrerpolicy', 'no-referrer');
    return renderImage(tokens, idx, options, env, self);
  };

  return md;
}

const mdParser = createMarkdownParser();

function renderFallbackBlock(label: string, rawCode: string): string {
  return `<div class="curio-fallback-block"><div class="curio-fallback-label">${escapeHtml(label)}</div><pre><code>${escapeHtml(rawCode)}</code></pre></div>`;
}

function renderInlineFallback(label: string, rawCode: string): string {
  return `<span class="curio-fallback-inline" title="${escapeHtml(label)}"><code>${escapeHtml(rawCode)}</code></span>`;
}

function renderPlainCodeBlock(code: string, lang: string, label?: string): string {
  const displayLang = escapeHtml(label || lang || 'text');
  return `<div class="curio-code-block"><div class="curio-code-header"><span>${displayLang}</span></div><pre><code>${escapeHtml(code)}</code></pre></div>`;
}

// Keep a single selectable source even when the visual DOM repeats or reorders symbols.
function renderSourceView(kind: 'math-inline' | 'math-block' | 'mermaid-block', visual: string, raw: string) {
  const tag = kind === 'math-inline' ? 'span' : 'div';
  const name = kind === 'mermaid-block' ? '图表' : '公式';
  return `<${tag} class="curio-${kind}"><span class="curio-visual" title="划选或点击引用整个${name}">${visual}</span><code class="curio-source" hidden>${escapeHtml(raw)}</code><button type="button" class="curio-source-toggle" aria-label="切换${name}源码" aria-pressed="false" title="切换源码，可划选局部">源码</button></${tag}>`;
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
        html: renderSourceView('math-block', rendered, expr),
        degraded: false,
      };
    }
    return {
      html: renderSourceView('math-inline', rendered, expr),
      degraded: false,
    };
  } catch {
    if (displayMode) {
      return {
        html: renderFallbackBlock('公式无法渲染，已显示源码', expr),
        degraded: true,
      };
    }
    return {
      html: renderInlineFallback('公式无法渲染，已显示源码', expr),
      degraded: true,
    };
  }
}

function renderMathWithLimit(
  rawExpr: string,
  isDisplay: boolean,
  mathCount: number,
  maxMath: number,
): { html: string; degraded: boolean } {
  if (mathCount > maxMath) {
    const label = '单条回答公式过多，已显示源码';
    return {
      html: isDisplay
        ? renderFallbackBlock(label, rawExpr)
        : renderInlineFallback(label, rawExpr),
      degraded: true,
    };
  }
  return renderKatexSafely(rawExpr, isDisplay);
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
      import('shiki/themes/vitesse-light.mjs'),
      import('shiki/themes/github-dark-dimmed.mjs'),
      import('shiki/themes/github-light.mjs'),
      import('shiki/themes/github-dark.mjs'),
      import('shiki/themes/everforest-light.mjs'),
      import('shiki/themes/everforest-dark.mjs'),
      import('shiki/themes/kanagawa-lotus.mjs'),
      import('shiki/themes/kanagawa-wave.mjs'),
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
    ]).then(
      ([
        core,
        engine,
        vitesseLight,
        githubDarkDimmed,
        githubLight,
        githubDark,
        everforestLight,
        everforestDark,
        kanagawaLotus,
        kanagawaWave,
        ...langs
      ]) =>
        core.createHighlighterCore({
          themes: [
            vitesseLight.default,
            githubDarkDimmed.default,
            githubLight.default,
            githubDark.default,
            everforestLight.default,
            everforestDark.default,
            kanagawaLotus.default,
            kanagawaWave.default,
          ],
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
  markdownTheme: MarkdownThemeId = DEFAULT_MARKDOWN_THEME,
): Promise<string> {
  const normalizedLang = LANG_ALIASES[lang.toLowerCase()] ?? lang.toLowerCase();
  const highlighter = await getShikiHighlighter();
  const loaded = highlighter.getLoadedLanguages();
  const effectiveLang = loaded.includes(normalizedLang) ? normalizedLang : 'text';
  const themeMeta = getMarkdownThemeOption(markdownTheme);
  const shikiTheme = theme === 'dark' ? themeMeta.shikiDarkTheme : themeMeta.shikiLightTheme;
  const highlighted = highlighter.codeToHtml(code, {
    lang: effectiveLang,
    theme: shikiTheme,
  });
  return `<div class="curio-code-block"><div class="curio-code-header"><span>${escapeHtml(lang || 'text')}</span></div>${highlighted}</div>`;
}

async function renderMermaidDiagram(code: string, theme: 'light' | 'dark'): Promise<string> {
  if (typeof document === 'undefined' || typeof SVGElement === 'undefined') {
    throw new Error('Mermaid requires browser SVG environment');
  }
  const run = async (): Promise<string> => {
    const mermaidModule = await import('mermaid');
    const mermaid = mermaidModule.default;
    if (mermaidInitializedTheme !== theme) {
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        // Native SVG labels survive sanitization without allowing foreignObject.
        htmlLabels: false,
        flowchart: { htmlLabels: false },
        theme: theme === 'dark' ? 'dark' : 'neutral',
        suppressErrorRendering: true,
      });
      mermaidInitializedTheme = theme;
    }
    mermaidRenderCounter += 1;
    const renderId = `curio-mermaid-${mermaidRenderCounter}`;
    const { svg } = await mermaid.render(renderId, code.trim());
    return svg;
  };
  const task = mermaidRenderQueue.then(run, run);
  mermaidRenderQueue = task.catch(() => undefined);
  return task;
}

function canRenderWithKatex(expr: string, displayMode: boolean): boolean {
  try {
    katex.renderToString(expr.trim(), {
      displayMode,
      throwOnError: true,
      strict: false,
      trust: false,
      maxSize: 20,
      maxExpand: 200,
    });
    return true;
  } catch {
    return false;
  }
}

function isStandaloneOnLines(source: string, startIdx: number, endIdx: number): boolean {
  const prevNewline = source.lastIndexOf('\n', startIdx - 1);
  const linePrefix = source.slice(prevNewline + 1, startIdx);
  if (!/^[ \t]*$/.test(linePrefix)) return false;

  const nextNewline = source.indexOf('\n', endIdx);
  const lineSuffix = source.slice(endIdx, nextNewline === -1 ? source.length : nextNewline);
  return /^[ \t]*$/.test(lineSuffix);
}

function looksLikeBareBracketMath(expr: string, displayMode: boolean): boolean {
  const trimmed = expr.trim();
  if (trimmed.length < 2) return false;
  if (trimmed.includes('CURIOBLOCKTOKEN')) return false;

  // 允许 \text{...}/\mathrm{...} 内出现文字，但禁止未包裹的中日韩散文误判为公式
  const withoutTextMacros = trimmed.replace(
    /\\(?:text|mathrm|mathbf|mathit|mathsf|operatorname)\{[^}]*\}/g,
    '',
  );
  if (/[\u3400-\u9fff]/.test(withoutTextMacros)) return false;

  const hasLatexCmd = /\\[a-zA-Z]{2,}|\\[,;:! ]/.test(trimmed);
  const hasBracedScript = /[_^]\{[^}]+\}/.test(trimmed);
  const hasSimpleScript =
    /(?:^|[^A-Za-z_])[A-Za-z0-9)\]}](?:_[A-Za-z0-9]|_(?=\\[A-Za-z])|\^[A-Za-z0-9+-])/.test(
      trimmed,
    );
  const hasMathOp = /[=<>+\-*/|]/.test(trimmed);

  if (!hasLatexCmd && !((hasBracedScript || hasSimpleScript) && hasMathOp)) {
    return false;
  }

  return canRenderWithKatex(trimmed, displayMode);
}

function extractBareBracketMath(
  source: string,
  createMathToken: (expr: string, kind: 'math-block' | 'math-inline') => string,
): string {
  let out = '';
  let cursor = 0;
  let i = 0;

  while (i < source.length) {
    if (source[i] !== '[') {
      i += 1;
      continue;
    }

    const prevChar = i > 0 ? source[i - 1] : '';
    if (prevChar === '\\' || prevChar === '!' || /[A-Za-z0-9_]/.test(prevChar)) {
      i += 1;
      continue;
    }

    if (source[i + 1] === '^') {
      i += 1;
      continue;
    }

    let depth = 1;
    let closeIdx = -1;
    let j = i + 1;

    while (j < source.length) {
      const ch = source[j];
      if (ch === '\\' && j + 1 < source.length) {
        j += 2;
        continue;
      }
      if (ch === '\n') {
        const restAfterNl = source.slice(j + 1);
        if (/^[ \t]*\n/.test(restAfterNl)) {
          break;
        }
      }
      if (ch === '[') {
        depth += 1;
      } else if (ch === ']') {
        depth -= 1;
        if (depth === 0) {
          closeIdx = j;
          break;
        }
      }
      j += 1;
    }

    if (closeIdx === -1) {
      i += 1;
      continue;
    }

    const nextChar = source[closeIdx + 1] ?? '';
    if (nextChar === '(' || nextChar === '[' || nextChar === ':') {
      i = closeIdx + 1;
      continue;
    }

    const lineStart = source.lastIndexOf('\n', i - 1) + 1;
    const beforeOnLine = source.slice(lineStart, i);
    const inner = source.slice(i + 1, closeIdx);
    const trimmed = inner.trim();

    if (/^\s*(?:[-*+]|\d+\.)\s+$/.test(beforeOnLine) && /^(?:x|X)?$/.test(trimmed)) {
      i = closeIdx + 1;
      continue;
    }

    const standalone = isStandaloneOnLines(source, i, closeIdx + 1) || trimmed.includes('\n');
    if (!looksLikeBareBracketMath(inner, standalone)) {
      i += 1;
      continue;
    }

    const kind: 'math-block' | 'math-inline' = standalone ? 'math-block' : 'math-inline';
    const token = createMathToken(inner, kind);
    out += source.slice(cursor, i);
    out += kind === 'math-block' ? `\n\n${token}\n\n` : token;
    i = closeIdx + 1;
    cursor = i;
  }

  out += source.slice(cursor);
  return out;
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

  let marker = 'CURIOBLOCKTOKEN';
  while (normalized.includes(marker)) marker += 'X';
  const makeToken = (prefix: string) => `${marker}${prefix}${counter++}ENDTOKEN`;

  const pushMath = (expr: string, kind: 'math-block' | 'math-inline') => {
    const token = makeToken(kind === 'math-block' ? 'DMATH' : 'IMATH');
    blocks.push({
      token,
      kind,
      raw: expr,
    });
    return token;
  };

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

  // 2. 保护行内反引号代码（含单反引号与多反引号），避免误解析其中的 $ / [] 符号
  const inlineCodeStash: Array<{ token: string; raw: string }> = [];
  working = working.replace(/(``+)([^\n]+?)\1|`([^`\n]+)`/g, (match) => {
    const token = makeToken('ICODE');
    inlineCodeStash.push({ token, raw: match });
    return token;
  });

  // 3. 提取块级数学公式 $$...$$ 与 \[...\]
  working = working.replace(/\$\$([\s\S]+?)\$\$/g, (_match, expr: string) => {
    const token = pushMath(expr, 'math-block');
    return `\n\n${token}\n\n`;
  });

  working = working.replace(
    /(^|[^\\])\\\[([\s\S]+?)\\\]/g,
    (fullMatch, lead: string, expr: string, offset: number, whole: string) => {
      if (/\n\s*\n/.test(expr)) return fullMatch;
      const start = offset + lead.length;
      const end = offset + fullMatch.length;
      const standalone = isStandaloneOnLines(whole, start, end) || expr.includes('\n');
      const kind: 'math-block' | 'math-inline' = standalone ? 'math-block' : 'math-inline';
      const token = pushMath(expr, kind);
      return kind === 'math-block' ? `${lead}\n\n${token}\n\n` : `${lead}${token}`;
    },
  );

  // 4. 提取行内数学公式 \(...\) 与 $...$（非首尾空格、不跨行）
  working = working.replace(/(^|[^\\])\\\(([\s\S]+?)\\\)/g, (fullMatch, lead: string, expr: string) => {
    if (/\n\s*\n/.test(expr)) return fullMatch;
    const token = pushMath(expr, 'math-inline');
    return `${lead}${token}`;
  });

  working = working.replace(
    /(^|[^\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)/g,
    (_match, lead: string, expr: string) => {
      const token = pushMath(expr, 'math-inline');
      return `${lead}${token}`;
    },
  );

  // 5. 提取裸方括号 LaTeX 公式（如 [ L_{\mathrm{sph}} = ... ]）
  working = extractBareBracketMath(working, pushMath);

  // 6. 还原行内代码
  for (const stash of inlineCodeStash) {
    working = working.replace(stash.token, () => stash.raw);
  }

  // 7. 流式未闭合代码块作为源码块追加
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

/**
 * 纯文本提取辅助：移除文本中已提取为不可选数学块的内容（含 $$、$、\[...\]、\(...\) 与 [ ... ] 公式）。
 */
export function stripMathBlocksForPlainText(lfMarkdown: string): string {
  const { preprocessed, blocks } = extractSpecialBlocks(lfMarkdown, false);
  let out = preprocessed;
  for (const block of blocks) {
    if (block.kind === 'math-block' || block.kind === 'math-inline') {
      out = out.replace(block.token, '');
    } else if (block.kind === 'code' || block.kind === 'mermaid') {
      const fence = '```' + (block.lang ?? '') + '\n' + block.raw + '\n```';
      out = out.replace(block.token, () => fence);
    }
  }
  return out;
}

function stripCssComments(css: string): string {
  let out = '';
  let quote: string | null = null;
  for (let i = 0; i < css.length; i += 1) {
    const ch = css[i];
    if (quote) {
      out += ch;
      if (ch === quote && css[i - 1] !== '\\') {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      out += ch;
      continue;
    }
    if (ch === '/' && css[i + 1] === '*') {
      const end = css.indexOf('*/', i + 2);
      if (end === -1) break;
      out += ' ';
      i = end + 1;
      continue;
    }
    out += ch;
  }
  return out;
}

function splitCssTopLevel(text: string, delimiter: string): string[] {
  const parts: string[] = [];
  let quote: string | null = null;
  let parenDepth = 0;
  let bracketDepth = 0;
  let start = 0;

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote) {
      if (ch === quote && text[i - 1] !== '\\') {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === '(') {
      parenDepth += 1;
    } else if (ch === ')' && parenDepth > 0) {
      parenDepth -= 1;
    } else if (ch === '[') {
      bracketDepth += 1;
    } else if (ch === ']' && bracketDepth > 0) {
      bracketDepth -= 1;
    } else if (ch === delimiter && parenDepth === 0 && bracketDepth === 0) {
      parts.push(text.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}

function hasOnlySafeFragmentUrls(value: string): boolean {
  const regex = /url\s*\(/gi;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(value)) !== null) {
    let i = match.index + match[0].length;
    let quote: string | null = null;
    let closeIdx = -1;
    while (i < value.length) {
      const ch = value[i];
      if (quote) {
        if (ch === quote) quote = null;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
      } else if (ch === ')') {
        closeIdx = i;
        break;
      }
      i += 1;
    }
    if (closeIdx === -1) return false;
    let inner = value.slice(match.index + match[0].length, closeIdx).trim();
    if (
      inner.length >= 2 &&
      ((inner.startsWith('"') && inner.endsWith('"')) ||
        (inner.startsWith("'") && inner.endsWith("'")))
    ) {
      inner = inner.slice(1, -1).trim();
    }
    if (!CSS_SAFE_FRAGMENT_URL_RE.test(inner)) {
      return false;
    }
  }
  return true;
}

function sanitizeCssDeclarations(rawDecls: string): string {
  const cleaned = stripCssComments(rawDecls);
  const safeDecls: string[] = [];

  for (const rawDecl of splitCssTopLevel(cleaned, ';')) {
    const trimmed = rawDecl.trim();
    if (!trimmed) continue;
    const colonIdx = trimmed.indexOf(':');
    if (colonIdx <= 0) continue;
    const prop = trimmed.slice(0, colonIdx).trim();
    const val = trimmed.slice(colonIdx + 1).trim();
    if (!prop || !val) continue;
    if (!CSS_PROP_NAME_RE.test(prop) || FORBIDDEN_CSS_PROPS.has(prop.toLowerCase())) continue;
    if (
      val.includes('<') ||
      val.includes('\\') ||
      val.includes('{') ||
      val.includes('}') ||
      val.includes('/*') ||
      val.includes('*/')
    ) {
      continue;
    }
    if (DANGEROUS_CSS_VALUE_RE.test(val)) continue;
    if (!hasOnlySafeFragmentUrls(val)) continue;
    safeDecls.push(`${prop}:${val}`);
  }

  return safeDecls.join(';');
}

function isScopedMermaidSelector(selector: string, svgId: string): boolean {
  const trimmed = selector.trim();
  if (!trimmed || trimmed.includes('<') || trimmed.includes('\\')) return false;
  const prefix = `#${svgId}`;
  if (!trimmed.startsWith(prefix)) return false;
  let i = prefix.length;
  if (i === trimmed.length) return true;
  if (!/^[\s.:#[>]/.test(trimmed[i])) return false;

  // 跳过根 SVG 自身的复合选择器（类、属性、伪类），检查首个组合器不能为兄弟组合器 (+/~)
  let parenDepth = 0;
  let bracketDepth = 0;
  let quote: string | null = null;
  while (i < trimmed.length) {
    const ch = trimmed[i];
    if (quote) {
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === '(') {
      parenDepth += 1;
    } else if (ch === ')' && parenDepth > 0) {
      parenDepth -= 1;
    } else if (ch === '[') {
      bracketDepth += 1;
    } else if (ch === ']' && bracketDepth > 0) {
      bracketDepth -= 1;
    } else if (parenDepth === 0 && bracketDepth === 0) {
      if (ch === '+' || ch === '~') return false;
      if (ch === '>') return true;
      if (/\s/.test(ch)) {
        const afterWs = trimmed.slice(i).trimStart();
        return !afterWs.startsWith('+') && !afterWs.startsWith('~');
      }
    }
    i += 1;
  }
  return parenDepth === 0 && bracketDepth === 0 && quote === null;
}

function extractCssBlocks(css: string): Array<{ prelude: string; body: string }> {
  const blocks: Array<{ prelude: string; body: string }> = [];
  let quote: string | null = null;
  let depth = 0;
  let start = 0;
  let prelude = '';
  let bodyStart = 0;

  for (let i = 0; i < css.length; i += 1) {
    const ch = css[i];
    if (quote) {
      if (ch === quote && css[i - 1] !== '\\') {
        quote = null;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (depth === 0) {
      if (ch === ';') {
        start = i + 1;
      } else if (ch === '{') {
        prelude = css.slice(start, i).trim();
        bodyStart = i + 1;
        depth = 1;
      }
    } else if (ch === '{') {
      depth += 1;
    } else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        blocks.push({ prelude, body: css.slice(bodyStart, i) });
        start = i + 1;
      }
    }
  }

  return blocks;
}

function sanitizeMermaidSvgCss(rawCss: string, svgId: string): string {
  if (!MERMAID_SVG_ID_RE.test(svgId)) return '';
  const cleaned = stripCssComments(rawCss);
  const safeRules: string[] = [];

  for (const { prelude, body } of extractCssBlocks(cleaned)) {
    if (!prelude || prelude.includes('<') || prelude.includes('\\')) continue;

    if (prelude.startsWith('@')) {
      const kfMatch = /^@keyframes\s+([a-zA-Z0-9_-]+)$/i.exec(prelude);
      if (!kfMatch || !CSS_KEYFRAME_NAME_RE.test(kfMatch[1])) continue;
      const safeSteps: string[] = [];
      for (const step of extractCssBlocks(body)) {
        const stops = step.prelude
          .split(',')
          .map((s) => s.trim())
          .filter((s) => CSS_KEYFRAME_STOP_RE.test(s));
        if (stops.length === 0) continue;
        const safeStepBody = sanitizeCssDeclarations(step.body);
        if (!safeStepBody) continue;
        safeSteps.push(`${stops.join(',')}{${safeStepBody}}`);
      }
      if (safeSteps.length > 0) {
        safeRules.push(`@keyframes ${kfMatch[1]}{${safeSteps.join('')}}`);
      }
      continue;
    }

    const safeSelectors = splitCssTopLevel(prelude, ',')
      .map((s) => s.trim())
      .filter((s) => isScopedMermaidSelector(s, svgId));
    if (safeSelectors.length === 0) continue;

    const safeBody = sanitizeCssDeclarations(body);
    if (!safeBody) continue;

    safeRules.push(`${safeSelectors.join(',')}{${safeBody}}`);
  }

  return safeRules.join('');
}

let purifierInstance: ReturnType<typeof DOMPurify> | null = null;

/**
 * 创建独立 DOMPurify 实例，避免在全局单例上注册钩子影响 Mermaid 内部的 DOMPurify 净化流程。
 */
function getMarkdownPurifier(): ReturnType<typeof DOMPurify> {
  if (purifierInstance) return purifierInstance;
  const instance = typeof window !== 'undefined' ? DOMPurify(window) : DOMPurify;
  instance.addHook('afterSanitizeElements', (node) => {
    if (node.nodeType !== 1) return;
    const el = node as Element;
    if (el.tagName.toLowerCase() !== 'style') return;
    const parent =
      el.parentNode && el.parentNode.nodeType === 1 ? (el.parentNode as Element) : null;
    const svgId = parent?.tagName.toLowerCase() === 'svg' ? (parent.getAttribute('id') ?? '') : '';
    const isMermaidSvg =
      MERMAID_SVG_ID_RE.test(svgId) && parent?.closest('.curio-mermaid-block') !== null;
    if (!isMermaidSvg) {
      el.remove();
      return;
    }
    const safeCss = sanitizeMermaidSvgCss(el.textContent ?? '', svgId);
    if (!safeCss) {
      el.remove();
      return;
    }
    el.textContent = safeCss;
  });
  instance.addHook('afterSanitizeAttributes', (node) => {
    if (node.nodeType === 1 && node.hasAttribute('style')) {
      const safeInlineStyle = sanitizeCssDeclarations(node.getAttribute('style') ?? '');
      if (safeInlineStyle) {
        node.setAttribute('style', safeInlineStyle);
      } else {
        node.removeAttribute('style');
      }
    }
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
  purifierInstance = instance;
  return instance;
}

export function sanitizeRenderedHtml(dirtyHtml: string): string {
  return getMarkdownPurifier().sanitize(dirtyHtml, {
    USE_PROFILES: { html: true, svg: true, svgFilters: true, mathMl: true },
    // 允许 Mermaid SVG 内部的 <style> 经 afterSanitizeElements 钩子做作用域净化，其余 <style> 一律移除
    FORBID_TAGS: ['script', 'iframe', 'object', 'embed', 'form', 'input'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'onfocus'],
    ADD_ATTR: [
      'target',
      'rel',
      'loading',
      'referrerpolicy',
      'data-non-selectable',
      'data-blocked-link',
      'data-ct-file-href',
      'data-ct-file-id',
      'data-invalid-citation',
      'title',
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
      return html.replace(wrapped, () => replacement);
    }
  }
  return html.replace(token, () => replacement);
}

function cpOffsetToUtf16(str: string, cpOffset: number): number {
  if (cpOffset <= 0) return 0;
  let cp = 0;
  let i = 0;
  while (i < str.length && cp < cpOffset) {
    const code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        i += 2;
        cp += 1;
        continue;
      }
    }
    i += 1;
    cp += 1;
  }
  return i;
}

function resolveSplitPositions(source: string, splitOffsets: readonly number[]): number[] {
  if (!source.trim()) return splitOffsets.map(() => 0);
  const starts = [0];
  for (const nl of source.matchAll(/\r\n?|\n/g)) {
    starts.push(nl.index + nl[0].length);
  }
  const blockTokens: ReturnType<MarkdownIt['parse']> = [];
  mdParser.block.parse(source.replace(/\r\n?/g, '\n'), mdParser, {}, blockTokens);

  const rawBlocks: Array<{ start: number; end: number }> = [];
  const fenceRanges: Array<{ start: number; end: number }> = [];
  for (const token of blockTokens) {
    if (token.level !== 0 || !token.map) continue;
    const [startLine, endLine] = token.map;
    const start = starts[startLine] ?? source.length;
    const end = starts[endLine] ?? source.length;
    if (end <= start) continue;
    if (token.type === 'fence') fenceRanges.push({ start, end });
    const prev = rawBlocks.at(-1);
    if (prev && start < prev.end) {
      prev.end = Math.max(prev.end, end);
    } else {
      rawBlocks.push({ start, end });
    }
  }

  // Mask fenced code blocks before scanning multi-line $$...$$ display math so
  // literal $$ inside code examples cannot merge unrelated blocks.
  let mathScan = source;
  if (fenceRanges.length) {
    let masked = '';
    let cursor = 0;
    for (const range of fenceRanges) {
      masked += source.slice(cursor, range.start) + ' '.repeat(range.end - range.start);
      cursor = range.end;
    }
    mathScan = masked + source.slice(cursor);
  }
  const mathRanges: Array<{ start: number; end: number }> = [];
  for (const match of mathScan.matchAll(/\$\$([\s\S]+?)\$\$/g)) {
    mathRanges.push({ start: match.index, end: match.index + match[0].length });
  }
  const blocks: Array<{ start: number; end: number }> = [];
  for (const block of rawBlocks) {
    const merged = { ...block };
    for (const math of mathRanges) {
      if (math.start < merged.end && math.end > merged.start) {
        merged.start = Math.min(merged.start, math.start);
        merged.end = Math.max(merged.end, math.end);
      }
    }
    const prev = blocks.at(-1);
    if (prev && merged.start < prev.end) {
      prev.end = Math.max(prev.end, merged.end);
    } else {
      blocks.push(merged);
    }
  }

  const positions: number[] = [];
  let floor = 0;
  for (const offset of splitOffsets) {
    const utf16 = cpOffsetToUtf16(source, Math.max(0, offset));
    let pos = 0;
    for (const block of blocks) {
      if (block.start < utf16) {
        pos = block.end;
      } else {
        break;
      }
    }
    pos = Math.max(floor, pos);
    floor = pos;
    positions.push(pos);
  }
  return positions;
}

function prepareSplitMarkdown(source: string, splitOffsets?: readonly number[]) {
  if (!splitOffsets?.length) {
    return {
      source,
      splitHtml: undefined as ((html: string) => { html: string; segments: string[] }) | undefined,
    };
  }
  const positions = resolveSplitPositions(source, splitOffsets);
  const uniqueCuts = Array.from(
    new Set(positions.filter((pos) => pos > 0 && pos < source.length)),
  ).sort((a, b) => a - b);

  if (!uniqueCuts.length) {
    return {
      source,
      splitHtml: (html: string) => {
        const segments = new Array<string>(positions.length + 1).fill('');
        const firstTrailing = positions.findIndex((pos) => pos >= source.length);
        const bodySlot = firstTrailing === -1 ? positions.length : firstTrailing;
        segments[bodySlot] = html;
        return { html, segments };
      },
    };
  }

  let marker = 'CURIOGUIDANCESPLIT';
  while (source.includes(marker)) marker += 'X';
  const tokens = uniqueCuts.map((_, idx) => `${marker}${idx}END`);
  let combined = '';
  let cursor = 0;
  for (let i = 0; i < uniqueCuts.length; i += 1) {
    const cut = uniqueCuts[i];
    combined += source.slice(cursor, cut) + `\n\n${tokens[i]}\n\n`;
    cursor = cut;
  }
  combined += source.slice(cursor);

  return {
    source: combined,
    splitHtml: (rendered: string) => {
      const pieces: string[] = [];
      let rest = rendered;
      for (const token of tokens) {
        const wrapped = `<p>${token}</p>`;
        const wrappedIdx = rest.indexOf(wrapped);
        if (wrappedIdx >= 0) {
          pieces.push(rest.slice(0, wrappedIdx));
          rest = rest.slice(wrappedIdx + wrapped.length);
        } else {
          const rawIdx = rest.indexOf(token);
          if (rawIdx >= 0) {
            pieces.push(rest.slice(0, rawIdx));
            rest = rest.slice(rawIdx + token.length);
          } else {
            pieces.push(rest);
            rest = '';
          }
        }
      }
      pieces.push(rest);

      const segments = new Array<string>(positions.length + 1).fill('');
      const cutIndexByPos = new Map(uniqueCuts.map((pos, idx) => [pos, idx]));
      let nextPiece = 0;
      for (let i = 0; i < positions.length; i += 1) {
        const pos = positions[i];
        if (pos <= 0) continue;
        const targetPiece =
          pos >= source.length ? pieces.length - 1 : (cutIndexByPos.get(pos) ?? -1);
        if (targetPiece >= nextPiece) {
          segments[i] = pieces.slice(nextPiece, targetPiece + 1).join('');
          nextPiece = targetPiece + 1;
        }
      }
      if (nextPiece < pieces.length) {
        segments[positions.length] = pieces.slice(nextPiece).join('');
      }
      return { html: pieces.join(''), segments };
    },
  };
}

function renderBase(source: string, streaming: boolean, filePreview = false) {
  const tasks = filePreview ? indexMarkdownTasks(mdParser, source) : undefined;
  const { preprocessed, blocks } = extractSpecialBlocks(tasks?.text ?? source, streaming);
  const env = { filePreview, streamSource: streaming ? preprocessed : undefined };
  if (!tasks) return { html: mdParser.render(preprocessed, env), blocks };

  const tokens = mdParser.parse(preprocessed, env);
  tasks.apply(tokens);
  // A list inside display math belongs to the formula, not to the task list.
  for (const block of blocks) block.raw = tasks.restore(block.raw);
  return { html: tasks.restore(mdParser.renderer.render(tokens, mdParser.options, env)), blocks };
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

  const split = prepareSplitMarkdown(rawMarkdown, options.splitOffsets);
  const base = renderBase(split.source, streaming, options.filePreview);
  let html = base.html;

  let codeCount = 0;
  let mathCount = 0;
  let mermaidCount = 0;
  let fallbackCount = 0;
  let hasAsyncBlocks = false;

  for (const block of base.blocks) {
    if (block.kind === 'math-block' || block.kind === 'math-inline') {
      mathCount += 1;
      const isDisplay = block.kind === 'math-block';
      const res = renderMathWithLimit(block.raw, isDisplay, mathCount, maxMath);
      if (res.degraded) fallbackCount += 1;
      html = replaceBlockToken(html, block.token, res.html, isDisplay);
      continue;
    }

    if (block.kind === 'mermaid') {
      mermaidCount += 1;
      if (mermaidCount > maxMermaid) {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('单条回答图表过多，已显示源码', block.raw),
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
        renderFallbackBlock('单条回答代码块过多，已显示源码', block.raw),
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

  const sanitized = sanitizeRenderedHtml(html);
  const finalized = split.splitHtml?.(sanitized);
  return {
    html: finalized ? finalized.html : sanitized,
    ...(finalized ? { segments: finalized.segments } : {}),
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
  const markdownTheme = options.markdownTheme ?? DEFAULT_MARKDOWN_THEME;
  const streaming = options.streaming ?? false;
  const maxCode = options.maxCodeBlocks ?? DEFAULT_MAX_CODE_BLOCKS;
  const maxMath = options.maxMathBlocks ?? DEFAULT_MAX_MATH_BLOCKS;
  const maxMermaid = options.maxMermaidBlocks ?? DEFAULT_MAX_MERMAID_BLOCKS;

  const split = prepareSplitMarkdown(rawMarkdown, options.splitOffsets);
  const base = renderBase(split.source, streaming, options.filePreview);
  let html = base.html;

  let codeCount = 0;
  let mathCount = 0;
  let mermaidCount = 0;
  let fallbackCount = 0;

  for (const block of base.blocks) {
    if (block.kind === 'math-block' || block.kind === 'math-inline') {
      mathCount += 1;
      const isDisplay = block.kind === 'math-block';
      const res = renderMathWithLimit(block.raw, isDisplay, mathCount, maxMath);
      if (res.degraded) fallbackCount += 1;
      html = replaceBlockToken(html, block.token, res.html, isDisplay);
      continue;
    }

    if (block.kind === 'mermaid') {
      mermaidCount += 1;
      if (mermaidCount > maxMermaid) {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('单条回答图表过多，已显示源码', block.raw),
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
        html = replaceBlockToken(html, block.token, renderSourceView('mermaid-block', svgBlock, block.raw), true);
      } catch {
        fallbackCount += 1;
        html = replaceBlockToken(
          html,
          block.token,
          renderFallbackBlock('图表无法渲染，已显示源码', block.raw),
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
        renderFallbackBlock('单条回答代码块过多，已显示源码', block.raw),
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
      const highlighted = await highlighter(block.raw, block.lang ?? '', theme, markdownTheme);
      html = replaceBlockToken(html, block.token, highlighted, true);
    } catch {
      fallbackCount += 1;
      html = replaceBlockToken(
        html,
        block.token,
        renderFallbackBlock(`代码高亮失败，已显示原文（${block.lang || 'text'}）`, block.raw),
        true,
      );
    }
  }

  const sanitized = sanitizeRenderedHtml(html);
  const finalized = split.splitHtml?.(sanitized);
  return {
    html: finalized ? finalized.html : sanitized,
    ...(finalized ? { segments: finalized.segments } : {}),
    hasAsyncBlocks: false,
    fallbackCount,
  };
}
