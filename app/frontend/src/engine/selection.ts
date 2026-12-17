import type { SelectionAnchor } from '@/types/api';
import {
  type CodePointTextEntry,
  NORMALIZATION_VERSION,
  NON_SELECTABLE_SELECTOR,
  REGION_SELECTOR,
  type SelectableTextModel,
  buildSelectableTextModel,
  isInsideNonSelectable,
  sliceByCodePoints,
} from './textModel';

export type SelectionRejectReason =
  | 'empty'
  | 'cross_message'
  | 'non_selectable'
  | 'unmappable';

export type SelectionExtractionResult =
  | {
      valid: true;
      anchor: SelectionAnchor;
    }
  | {
      valid: false;
      reason: SelectionRejectReason;
      message: string;
    };

const CONTEXT_WINDOW_CODE_POINTS = 16;

/** 逐行判断右键是否落在真实选文上，保留浏览器的复制菜单。 */
export function isPointInSelection(event: MouseEvent): boolean {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed) return false;
  for (let i = 0; i < selection.rangeCount; i++) {
    const range = selection.getRangeAt(i);
    for (const rect of range.getClientRects()) {
      if (
        event.clientX >= rect.left &&
        event.clientX <= rect.right &&
        event.clientY >= rect.top &&
        event.clientY <= rect.bottom
      ) return true;
    }
  }
  return false;
}

function isDescendantOrSelf(node: Node, root: Element): boolean {
  return node === root || root.contains(node);
}

/**
 * 检查 Range 是否触及或跨越了任意不可选区域（语言栏、角标等）
 */
function rangeIntersectsNonSelectable(range: Range, root: Element): boolean {
  if (
    isInsideNonSelectable(range.startContainer, root) ||
    isInsideNonSelectable(range.endContainer, root)
  ) {
    return true;
  }

  const forbiddenNodes = root.querySelectorAll(NON_SELECTABLE_SELECTOR);
  for (const el of Array.from(forbiddenNodes)) {
    try {
      if (range.intersectsNode(el)) {
        // 忽略恰好边界紧贴不可选块之外且未包入块内内容的情况
        // DOM 规范：START_TO_END 比较 context.end vs source.start；END_TO_START 比较 context.start vs source.end
        const elRange = root.ownerDocument.createRange();
        elRange.selectNodeContents(el);
        const endsBeforeOrAtStart =
          range.compareBoundaryPoints(Range.START_TO_END, elRange) <= 0;
        const startsAtOrAfterEnd =
          range.compareBoundaryPoints(Range.END_TO_START, elRange) >= 0;
        if (!endsBeforeOrAtStart && !startsAtOrAfterEnd) {
          return true;
        }
      }
    } catch {
      // jsdom 兼容兜底：逐个检查公共祖先
      if (range.commonAncestorContainer.contains(el)) {
        const elRange = root.ownerDocument.createRange();
        elRange.selectNode(el);
        if (
          range.compareBoundaryPoints(Range.START_TO_START, elRange) <= 0 &&
          range.compareBoundaryPoints(Range.END_TO_END, elRange) >= 0
        ) {
          return true;
        }
      }
    }
  }
  return false;
}

/**
 * 在 Text 节点的 cpToUtf16 映射表中，将 UTF-16 偏移量换算为该节点内相对码点偏移
 */
function utf16ToEntryCodePoint(entry: CodePointTextEntry, utf16Offset: number): number {
  const clamped = Math.max(0, Math.min(utf16Offset, entry.node.data.length));
  const map = entry.cpToUtf16;
  // 二分查找最大 idx 使得 map[idx] <= clamped
  let low = 0;
  let high = map.length - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (map[mid] <= clamped) {
      low = mid;
    } else {
      high = mid - 1;
    }
  }
  return entry.cpStart + low;
}

/**
 * 将任意 DOM 边界点 (container, offset) 解析为规范化纯文本中的 Unicode 码点偏移
 */
function resolveDomPointToCodePoint(
  container: Node,
  offset: number,
  model: SelectableTextModel,
  isEnd: boolean,
): number | null {
  if (container.nodeType === 3) {
    const entry = model.entries.find((e) => e.node === container);
    if (!entry) return null;
    return utf16ToEntryCodePoint(entry, offset);
  }

  if (container.nodeType === 1) {
    const el = container as Element;
    const childCount = el.childNodes.length;
    const clampedIdx = Math.max(0, Math.min(offset, childCount));

    // 查找紧随该边界位置之后的第一个映射 Text 节点，或之前的最后一个映射 Text 节点
    if (!isEnd) {
      for (let i = clampedIdx; i < childCount; i++) {
        const child = el.childNodes[i];
        const firstEntry = model.entries.find(
          (e) => e.node === child || child.contains(e.node),
        );
        if (firstEntry) return firstEntry.cpStart;
      }
      for (let i = clampedIdx - 1; i >= 0; i--) {
        const child = el.childNodes[i];
        for (let j = model.entries.length - 1; j >= 0; j--) {
          if (model.entries[j].node === child || child.contains(model.entries[j].node)) {
            return model.entries[j].cpEnd;
          }
        }
      }
    } else {
      for (let i = clampedIdx - 1; i >= 0; i--) {
        const child = el.childNodes[i];
        for (let j = model.entries.length - 1; j >= 0; j--) {
          if (model.entries[j].node === child || child.contains(model.entries[j].node)) {
            return model.entries[j].cpEnd;
          }
        }
      }
      for (let i = clampedIdx; i < childCount; i++) {
        const child = el.childNodes[i];
        const firstEntry = model.entries.find(
          (e) => e.node === child || child.contains(e.node),
        );
        if (firstEntry) return firstEntry.cpStart;
      }
    }
  }
  return null;
}

/**
 * 从浏览器 DOM Range 提取规范化左闭右开 Unicode 码点锚点 [start_offset, end_offset)
 */
export function extractAnchorFromRange(
  range: Range,
  root: Element,
  messageVersionId: string,
): SelectionExtractionResult {
  if (range.collapsed) {
    return {
      valid: false,
      reason: 'empty',
      message: '请先划选非空文本片段。',
    };
  }

  if (
    !isDescendantOrSelf(range.startContainer, root) ||
    !isDescendantOrSelf(range.endContainer, root)
  ) {
    return {
      valid: false,
      reason: 'cross_message',
      message: '不支持跨消息划词，请在单条已完成回答内选择内容。',
    };
  }

  const elementOf = (node: Node) => node.nodeType === 1 ? node as Element : node.parentElement;
  const start = elementOf(range.startContainer);
  const region = start?.closest(REGION_SELECTOR);
  const crossesRegion = region !== elementOf(range.endContainer)?.closest(REGION_SELECTOR) ||
    (!region && Array.from(root.querySelectorAll(REGION_SELECTOR)).some(el => range.intersectsNode(el)));
  if (crossesRegion || rangeIntersectsNonSelectable(range, root)) {
    return {
      valid: false,
      reason: 'non_selectable',
      message: '请在同一正文区域、代码块、公式或图表内划选，避开按钮和角标。',
    };
  }

  // Visual glyphs can be reordered or duplicated. Partial selection uses source view.
  const visual = start?.closest('.curio-visual');
  if (visual && visual.contains(range.endContainer)) {
    const source = region?.querySelector('.curio-source');
    if (!source) return { valid: false, reason: 'unmappable', message: '未找到源码。' };
    range = root.ownerDocument.createRange();
    range.selectNodeContents(source);
  }

  const model = buildSelectableTextModel(root);
  const startOffset = resolveDomPointToCodePoint(
    range.startContainer,
    range.startOffset,
    model,
    false,
  );
  const endOffset = resolveDomPointToCodePoint(
    range.endContainer,
    range.endOffset,
    model,
    true,
  );

  if (startOffset === null || endOffset === null || endOffset <= startOffset) {
    return {
      valid: false,
      reason: 'unmappable',
      message: '无法将所选内容映射为有效文本区间。',
    };
  }

  const exactText = sliceByCodePoints(model.normalizedText, startOffset, endOffset);
  if (exactText.trim().length === 0) {
    return {
      valid: false,
      reason: 'empty',
      message: '选区仅包含空白字符，请重新划选。',
    };
  }

  const prefix = sliceByCodePoints(
    model.normalizedText,
    Math.max(0, startOffset - CONTEXT_WINDOW_CODE_POINTS),
    startOffset,
  );
  const suffix = sliceByCodePoints(
    model.normalizedText,
    endOffset,
    endOffset + CONTEXT_WINDOW_CODE_POINTS,
  );

  return {
    valid: true,
    anchor: {
      message_version_id: messageVersionId,
      start_offset: startOffset,
      end_offset: endOffset,
      exact_text: exactText,
      prefix,
      suffix,
      normalization_version: NORMALIZATION_VERSION,
    },
  };
}
