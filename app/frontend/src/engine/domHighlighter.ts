import type { AnchorRecord } from '@/types/api';
import { locateAnchor } from './anchorLocator';
import { type HighlightSegment, type LocatedAnchor, splitHighlightSegments } from './highlightSegments';
import { buildSelectableTextModel } from './textModel';

export function setSourceVisible(source: HTMLElement, visible: boolean) {
  const visual = source.previousElementSibling;
  const toggle = source.nextElementSibling;
  if (!(visual instanceof HTMLElement) || !toggle) return;
  source.hidden = !visible;
  visual.hidden = visible;
  toggle.setAttribute('aria-pressed', String(visible));
  toggle.textContent = visible ? '渲染' : '源码';
}

export interface DomHighlightReport {
  locatedAnchorIds: string[];
  failedAnchors: AnchorRecord[];
  segments: HighlightSegment[];
  flashElement: HTMLElement | null;
}

/**
 * 清除容器内既有锚点高亮标记与角标，恢复原始文本节点结构（保证幂等重绘）
 */
export function clearDomHighlights(root: Element): void {
  for (const visual of root.querySelectorAll('.curio-visual[data-anchor-ids]')) {
    visual.removeAttribute('data-anchor-ids');
    visual.classList.remove('curio-anchor-mark', 'curio-anchor-flash');
  }
  const badges = root.querySelectorAll('.curio-anchor-badge');
  for (const badge of Array.from(badges)) {
    badge.remove();
  }

  const marks = root.querySelectorAll('mark.curio-anchor-mark');
  for (const mark of Array.from(marks)) {
    const parent = mark.parentNode;
    if (!parent) continue;
    while (mark.firstChild) {
      parent.insertBefore(mark.firstChild, mark);
    }
    parent.removeChild(mark);
  }
  root.normalize();
}

/**
 * 将锚点列表以不重叠分段方式渲染到消息 DOM 正文中：
 * - 单分支：彩色虚线下划线 (.curio-anchor-mark)
 * - 多分支重叠：加深加粗下划线 (.curio-anchor-mark--overlap) + 末尾迷你角标 (.curio-anchor-badge)
 * - 子跳父定位成功：对目标区间添加柔和闪烁类 (.curio-anchor-flash)
 * - 定位失败/歧义：写入 failedAnchors，绝不猜测高亮
 */
export function applyHighlightsToDom(
  root: Element,
  anchors: AnchorRecord[],
  options: { flashAnchorId?: string | null } = {},
): DomHighlightReport {
  clearDomHighlights(root);

  const selections = anchors.filter((anchor) => anchor.kind !== 'answer');
  if (selections.length === 0) {
    return {
      locatedAnchorIds: [],
      failedAnchors: [],
      segments: [],
      flashElement: null,
    };
  }

  const model = buildSelectableTextModel(root);
  const located: LocatedAnchor[] = [];
  const failedAnchors: AnchorRecord[] = [];

  for (const anchor of selections) {
    const loc = locateAnchor(model.normalizedText, anchor);
    if (loc.found) {
      located.push({ anchor, start: loc.start, end: loc.end });
    } else {
      failedAnchors.push(anchor);
    }
  }

  const segments = splitHighlightSegments(located);
  if (segments.length === 0) {
    return {
      locatedAnchorIds: [],
      failedAnchors,
      segments: [],
      flashElement: null,
    };
  }

  const doc = root.ownerDocument;
  let flashElement: HTMLElement | null = null;
  const flashId = options.flashAnchorId ?? null;

  // Compare before splitting text nodes or inserting overlap badges.
  const flash = located.find(item => item.anchor.id === flashId);
  if (flash) {
    const entry = model.entries.find(e => e.cpStart <= flash.start && flash.start < e.cpEnd);
    const source = entry?.node.parentElement?.closest<HTMLElement>('.curio-source');
    if (source && source.textContent !== flash.anchor.exact_text) setSourceVisible(source, true);
  }

  // 为了不在遍历中破坏后续 Text 节点偏移，按 Text 节点逐个拆分重建
  const badgePlacedForSegment = new Set<number>();

  for (const entry of model.entries) {
    // 找出与该 Text 节点有交集的所有 segment（按起点升序）
    const overlappingIndices: number[] = [];
    for (let sIdx = 0; sIdx < segments.length; sIdx++) {
      const seg = segments[sIdx];
      if (seg.end > entry.cpStart && seg.start < entry.cpEnd) {
        overlappingIndices.push(sIdx);
      }
    }
    if (overlappingIndices.length === 0) continue;

    const parent = entry.node.parentNode;
    if (!parent) continue;

    const raw = entry.node.data;
    const frag = doc.createDocumentFragment();
    let localCpCursor = 0;
    const entryLen = entry.cpEnd - entry.cpStart;

    for (const sIdx of overlappingIndices) {
      const seg = segments[sIdx];
      const segLocalStart = Math.max(0, seg.start - entry.cpStart);
      const segLocalEnd = Math.min(entryLen, seg.end - entry.cpStart);

      if (segLocalStart > localCpCursor) {
        const beforeUtf16Start = entry.cpToUtf16[localCpCursor];
        const beforeUtf16End = entry.cpToUtf16[segLocalStart];
        const plainBefore = raw.slice(beforeUtf16Start, beforeUtf16End);
        if (plainBefore) frag.appendChild(doc.createTextNode(plainBefore));
      }

      const markUtf16Start = entry.cpToUtf16[segLocalStart];
      const markUtf16End = entry.cpToUtf16[segLocalEnd];
      const markText = raw.slice(markUtf16Start, markUtf16End);

      if (markText) {
        const anchorIds = seg.anchors.map((a) => a.id);
        const mark = doc.createElement('mark');
        mark.className = seg.isOverlap
          ? 'curio-anchor-mark curio-anchor-mark--overlap'
          : 'curio-anchor-mark';
        if (flashId && anchorIds.includes(flashId)) {
          mark.classList.add('curio-anchor-flash');
          if (!flashElement) flashElement = mark;
        }
        mark.setAttribute('data-anchor-ids', anchorIds.join(','));
        mark.setAttribute('role', 'button');
        mark.setAttribute('tabindex', '0');
        mark.setAttribute(
          'title',
          seg.anchors.length === 1
            ? `跳转子分支：${seg.anchors[0].child_branch_title}`
            : `包含 ${seg.anchors.length} 个关联子分支，点击选择`,
        );
        mark.textContent = markText;
        frag.appendChild(mark);

        // 若该段在此节点结束且需要展示重叠角标，在末尾插入不可选角标
        const segmentEndsHere = seg.end <= entry.cpEnd;
        if (seg.showOverlapBadge && segmentEndsHere && !badgePlacedForSegment.has(sIdx)) {
          badgePlacedForSegment.add(sIdx);
          const badge = doc.createElement('span');
          badge.className = 'curio-anchor-badge';
          badge.setAttribute('data-non-selectable', 'true');
          badge.setAttribute('data-anchor-ids', anchorIds.join(','));
          badge.setAttribute('aria-label', `${seg.anchors.length} 个子分支`);
          badge.textContent = String(seg.anchors.length);
          frag.appendChild(badge);
        }
      }

      localCpCursor = segLocalEnd;
    }

    if (localCpCursor < entryLen) {
      const afterUtf16Start = entry.cpToUtf16[localCpCursor];
      const plainAfter = raw.slice(afterUtf16Start);
      if (plainAfter) frag.appendChild(doc.createTextNode(plainAfter));
    }

    parent.replaceChild(frag, entry.node);
  }

  // Mirror links without modifying KaTeX or SVG internals.
  for (const source of root.querySelectorAll<HTMLElement>('.curio-source')) {
    const visual = source.previousElementSibling;
    if (!(visual instanceof HTMLElement)) continue;
    const ids = new Set<string>();
    for (const mark of source.querySelectorAll('mark[data-anchor-ids]')) {
      for (const id of (mark.getAttribute('data-anchor-ids') ?? '').split(',')) ids.add(id);
    }
    if (!ids.size) continue;
    visual.dataset.anchorIds = [...ids].join(',');
    visual.classList.add('curio-anchor-mark');
    if (source.hidden && flashId && ids.has(flashId)) {
      visual.classList.add('curio-anchor-flash');
      flashElement = visual;
    }
  }

  return {
    locatedAnchorIds: located.map((l) => l.anchor.id),
    failedAnchors,
    segments,
    flashElement,
  };
}
