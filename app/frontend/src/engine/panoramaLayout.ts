import type { BranchNodeSummary } from '@/types/api';

export const PANORAMA_NODE_WIDTH = 224;
export const PANORAMA_NODE_HEIGHT = 56;
export const PANORAMA_HORIZONTAL_GAP = 76;
export const PANORAMA_VERTICAL_GAP = 22;

export const PANORAMA_MIN_SCALE = 0.2;
export const PANORAMA_MAX_SCALE = 2.0;

export interface ManualNodeOffset {
  dx: number;
  dy: number;
}

export interface PanoramaViewport {
  x: number;
  y: number;
  scale: number;
}

export interface PanoramaLayoutNode {
  branch: BranchNodeSummary;
  x: number;
  y: number;
  width: number;
  height: number;
  hasChildren: boolean;
  isCollapsed: boolean;
  hiddenDescendantCount: number;
}

export interface PanoramaLayoutEdge {
  id: string;
  parentId: string;
  childId: string;
  path: string;
  startX: number;
  startY: number;
  endX: number;
  endY: number;
}

export interface PanoramaBounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  width: number;
  height: number;
}

export interface PanoramaLayoutResult {
  nodes: PanoramaLayoutNode[];
  nodesById: Record<string, PanoramaLayoutNode>;
  edges: PanoramaLayoutEdge[];
  bounds: PanoramaBounds;
  maxDepth: number;
}

/**
 * 构建父子邻接表并计算全树后代总数（含折叠子树）。
 */
export function buildBranchChildrenMap(
  branches: BranchNodeSummary[],
): Record<string, BranchNodeSummary[]> {
  const map: Record<string, BranchNodeSummary[]> = {};
  for (const b of branches) {
    const key = b.parent_branch_id ?? '__root__';
    if (!map[key]) map[key] = [];
    map[key].push(b);
  }
  return map;
}

export function countAllDescendants(
  branchId: string,
  childrenMap: Record<string, BranchNodeSummary[]>,
): number {
  let count = 0;
  const stack = [...(childrenMap[branchId] ?? [])];
  const visited = new Set<string>([branchId]);
  while (stack.length > 0) {
    const cur = stack.pop()!;
    if (visited.has(cur.id)) continue;
    visited.add(cur.id);
    count += 1;
    for (const child of childrenMap[cur.id] ?? []) {
      stack.push(child);
    }
  }
  return count;
}

/**
 * 生成从左到右的三次贝塞尔平滑连接曲线。
 */
export function buildBezierEdgePath(
  startX: number,
  startY: number,
  endX: number,
  endY: number,
): string {
  const dx = Math.max(28, Math.abs(endX - startX) * 0.5);
  const cp1x = startX + dx;
  const cp2x = endX - dx;
  return `M ${startX} ${startY} C ${cp1x} ${startY}, ${cp2x} ${endY}, ${endX} ${endY}`;
}

/**
 * 计算从左到右横向树形全景图布局（纯 TS，无 Vue/DOM 依赖）。
 */
export function computeHorizontalTreeLayout(
  branches: BranchNodeSummary[],
  options?: {
    collapsedIds?: ReadonlySet<string>;
    manualOffsets?: Record<string, ManualNodeOffset>;
  },
): PanoramaLayoutResult {
  const collapsedIds = options?.collapsedIds ?? new Set<string>();
  const manualOffsets = options?.manualOffsets ?? {};
  const childrenMap = buildBranchChildrenMap(branches);
  const roots = childrenMap['__root__'] ?? [];

  let maxDepth = 0;
  for (const b of branches) {
    if (b.depth > maxDepth) maxDepth = b.depth;
  }

  if (roots.length === 0) {
    return {
      nodes: [],
      nodesById: {},
      edges: [],
      bounds: { minX: 0, minY: 0, maxX: 0, maxY: 0, width: 0, height: 0 },
      maxDepth,
    };
  }

  // 1. 自底向上计算每个可见子树占用的总高度
  const subtreeHeight = new Map<string, number>();
  const measureHeight = (node: BranchNodeSummary, visited: Set<string>): number => {
    if (visited.has(node.id)) return PANORAMA_NODE_HEIGHT;
    visited.add(node.id);
    const children = childrenMap[node.id] ?? [];
    if (children.length === 0 || collapsedIds.has(node.id)) {
      subtreeHeight.set(node.id, PANORAMA_NODE_HEIGHT);
      return PANORAMA_NODE_HEIGHT;
    }
    let total = 0;
    for (let i = 0; i < children.length; i += 1) {
      if (i > 0) total += PANORAMA_VERTICAL_GAP;
      total += measureHeight(children[i], visited);
    }
    const resolved = Math.max(PANORAMA_NODE_HEIGHT, total);
    subtreeHeight.set(node.id, resolved);
    return resolved;
  };

  const measured = new Set<string>();
  for (const root of roots) {
    measureHeight(root, measured);
  }

  // 2. 自顶向下分配绝对坐标（左父右子，父节点垂直居中于其直接可见子树）
  const nodes: PanoramaLayoutNode[] = [];
  const nodesById: Record<string, PanoramaLayoutNode> = {};
  const placed = new Set<string>();

  const placeNode = (node: BranchNodeSummary, depth: number, topY: number) => {
    if (placed.has(node.id)) return;
    placed.add(node.id);

    const spanH = subtreeHeight.get(node.id) ?? PANORAMA_NODE_HEIGHT;
    const baseX = depth * (PANORAMA_NODE_WIDTH + PANORAMA_HORIZONTAL_GAP);
    const baseY = topY + (spanH - PANORAMA_NODE_HEIGHT) / 2;
    const offset = manualOffsets[node.id];
    const x = Math.round(baseX + (offset?.dx ?? 0));
    const y = Math.round(baseY + (offset?.dy ?? 0));

    const allChildren = childrenMap[node.id] ?? [];
    const hasChildren = allChildren.length > 0;
    const isCollapsed = hasChildren && collapsedIds.has(node.id);
    const hiddenDescendantCount = isCollapsed ? countAllDescendants(node.id, childrenMap) : 0;

    const layoutNode: PanoramaLayoutNode = {
      branch: node,
      x,
      y,
      width: PANORAMA_NODE_WIDTH,
      height: PANORAMA_NODE_HEIGHT,
      hasChildren,
      isCollapsed,
      hiddenDescendantCount,
    };
    nodes.push(layoutNode);
    nodesById[node.id] = layoutNode;

    if (hasChildren && !isCollapsed) {
      let cursorY = topY;
      for (const child of allChildren) {
        const childSpan = subtreeHeight.get(child.id) ?? PANORAMA_NODE_HEIGHT;
        placeNode(child, depth + 1, cursorY);
        cursorY += childSpan + PANORAMA_VERTICAL_GAP;
      }
    }
  };

  let rootCursorY = 0;
  for (const root of roots) {
    const span = subtreeHeight.get(root.id) ?? PANORAMA_NODE_HEIGHT;
    placeNode(root, 0, rootCursorY);
    rootCursorY += span + PANORAMA_VERTICAL_GAP * 2;
  }

  // 3. 构建全部可见父子平滑贝塞尔连线
  const edges: PanoramaLayoutEdge[] = [];
  for (const node of nodes) {
    const pid = node.branch.parent_branch_id;
    if (!pid) continue;
    const parent = nodesById[pid];
    if (!parent) continue;
    const startX = parent.x + parent.width;
    const startY = parent.y + parent.height / 2;
    const endX = node.x;
    const endY = node.y + node.height / 2;
    edges.push({
      id: `${pid}->${node.branch.id}`,
      parentId: pid,
      childId: node.branch.id,
      path: buildBezierEdgePath(startX, startY, endX, endY),
      startX,
      startY,
      endX,
      endY,
    });
  }

  // 4. 计算整棵可见树包围盒
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const n of nodes) {
    if (n.x < minX) minX = n.x;
    if (n.y < minY) minY = n.y;
    if (n.x + n.width > maxX) maxX = n.x + n.width;
    if (n.y + n.height > maxY) maxY = n.y + n.height;
  }

  return {
    nodes,
    nodesById,
    edges,
    bounds: {
      minX,
      minY,
      maxX,
      maxY,
      width: Math.max(0, maxX - minX),
      height: Math.max(0, maxY - minY),
    },
    maxDepth,
  };
}

/**
 * 获取从根节点到目标节点的完整祖先 ID 集合（含目标节点自身）。
 */
export function getAncestorIdSet(
  branches: BranchNodeSummary[],
  targetBranchId: string | null,
): Set<string> {
  const result = new Set<string>();
  if (!targetBranchId) return result;
  const byId = new Map<string, BranchNodeSummary>();
  for (const b of branches) {
    byId.set(b.id, b);
  }
  let cur = byId.get(targetBranchId) ?? null;
  while (cur && !result.has(cur.id)) {
    result.add(cur.id);
    cur = cur.parent_branch_id ? (byId.get(cur.parent_branch_id) ?? null) : null;
  }
  return result;
}

/**
 * 生成「折叠到第 N 层」所需的 collapsedIds 集合（depth >= maxVisibleDepth 且有子分支的节点折叠）。
 */
export function computeCollapseToDepthSet(
  branches: BranchNodeSummary[],
  maxVisibleDepth: number,
): Set<string> {
  const childrenMap = buildBranchChildrenMap(branches);
  const collapsed = new Set<string>();
  for (const b of branches) {
    if (b.depth >= maxVisibleDepth && (childrenMap[b.id]?.length ?? 0) > 0) {
      collapsed.add(b.id);
    }
  }
  return collapsed;
}

export function clampPanoramaScale(scale: number): number {
  return Math.min(PANORAMA_MAX_SCALE, Math.max(PANORAMA_MIN_SCALE, scale));
}

/**
 * 计算自适应整棵树的居中视口参数。
 */
export function computeFitViewport(
  bounds: PanoramaBounds,
  viewportWidth: number,
  viewportHeight: number,
  padding = 72,
): PanoramaViewport {
  if (viewportWidth <= 0 || viewportHeight <= 0 || bounds.width <= 0 || bounds.height <= 0) {
    return { x: padding, y: padding, scale: 1 };
  }
  const availW = Math.max(120, viewportWidth - padding * 2);
  const availH = Math.max(120, viewportHeight - padding * 2);
  const rawScale = Math.min(availW / bounds.width, availH / bounds.height, 1.15);
  const scale = clampPanoramaScale(Number(rawScale.toFixed(3)));
  const contentW = bounds.width * scale;
  const contentH = bounds.height * scale;
  const x = Math.round((viewportWidth - contentW) / 2 - bounds.minX * scale);
  const y = Math.round((viewportHeight - contentH) / 2 - bounds.minY * scale);
  return { x, y, scale };
}

/**
 * 计算居中聚焦单个节点的视口参数。
 */
export function computeFocusNodeViewport(
  node: PanoramaLayoutNode,
  viewportWidth: number,
  viewportHeight: number,
  targetScale = 1,
): PanoramaViewport {
  const scale = clampPanoramaScale(targetScale);
  const centerX = node.x + node.width / 2;
  const centerY = node.y + node.height / 2;
  return {
    x: Math.round(viewportWidth / 2 - centerX * scale),
    y: Math.round(viewportHeight / 2 - centerY * scale),
    scale,
  };
}
