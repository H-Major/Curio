import type { SelectionAnchorRecord } from '@/types/api';

export interface LocatedAnchor {
  anchor: SelectionAnchorRecord;
  start: number;
  end: number;
}

export interface HighlightSegment {
  /** 左闭右开 Unicode 码点区间 [start, end) */
  start: number;
  end: number;
  anchors: SelectionAnchorRecord[];
  isOverlap: boolean;
  /** 是否在该分段末尾渲染重叠数量迷你角标（如 2、3） */
  showOverlapBadge: boolean;
}

/**
 * 将可能相互重叠、包含或完全重合的锚点区间，按区间端点拆分为严格互不重叠的高亮分段。
 * 每段携带命中的全部子分支关联，重叠段在末尾展示迷你角标。
 */
export function splitHighlightSegments(locatedAnchors: LocatedAnchor[]): HighlightSegment[] {
  const valid = locatedAnchors.filter((item) => item.end > item.start);
  if (valid.length === 0) return [];

  const pointSet = new Set<number>();
  for (const item of valid) {
    pointSet.add(item.start);
    pointSet.add(item.end);
  }
  const points = Array.from(pointSet).sort((a, b) => a - b);

  const segments: HighlightSegment[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const segStart = points[i];
    const segEnd = points[i + 1];
    if (segEnd <= segStart) continue;

    const covering = valid
      .filter((item) => item.start <= segStart && item.end >= segEnd)
      .map((item) => item.anchor);

    if (covering.length === 0) continue;

    // 同一锚点 ID 去重
    const uniqueMap = new Map<string, SelectionAnchorRecord>();
    for (const a of covering) {
      uniqueMap.set(a.id, a);
    }
    const anchors = Array.from(uniqueMap.values());

    segments.push({
      start: segStart,
      end: segEnd,
      anchors,
      isOverlap: anchors.length > 1,
      showOverlapBadge: false,
    });
  }

  // 对每个重叠分段标记末尾角标：若相邻下一段具有完全相同的重叠锚点集合则合并到末尾显示
  for (let i = 0; i < segments.length; i++) {
    const seg = segments[i];
    if (!seg.isOverlap) continue;
    const next = segments[i + 1];
    const nextSameSet =
      next &&
      next.start === seg.end &&
      next.anchors.length === seg.anchors.length &&
      next.anchors.every((a, idx) => a.id === seg.anchors[idx].id);
    if (!nextSameSet) {
      seg.showOverlapBadge = true;
    }
  }

  return segments;
}
