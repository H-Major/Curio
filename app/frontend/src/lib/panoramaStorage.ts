import {
  type ManualNodeOffset,
  type PanoramaViewport,
  clampPanoramaScale,
} from '@/engine/panoramaLayout';

const STORAGE_PREFIX = 'curiotree.panorama.v1';

export interface PersistedPanoramaTreeState {
  viewport: PanoramaViewport | null;
  collapsedIds: string[];
  manualOffsets: Record<string, ManualNodeOffset>;
}

function keyFor(treeId: string): string {
  return `${STORAGE_PREFIX}.${treeId}`;
}

export function loadPanoramaTreeState(treeId: string, legacy?: string): PersistedPanoramaTreeState {
  const empty: PersistedPanoramaTreeState = {
    viewport: null,
    collapsedIds: [],
    manualOffsets: {},
  };
  if (typeof localStorage === 'undefined' || !treeId) return empty;
  try {
    let raw = localStorage.getItem(keyFor(treeId));
    if (!raw && legacy && treeId !== legacy) {
      raw = localStorage.getItem(keyFor(legacy));
      if (raw) {
        localStorage.setItem(keyFor(treeId), raw);
        localStorage.removeItem(keyFor(legacy));
      }
    }
    if (!raw) return empty;
    const parsed = JSON.parse(raw) as Partial<PersistedPanoramaTreeState>;
    const vp = parsed.viewport;
    const viewport =
      vp &&
      typeof vp.x === 'number' &&
      Number.isFinite(vp.x) &&
      typeof vp.y === 'number' &&
      Number.isFinite(vp.y) &&
      typeof vp.scale === 'number' &&
      Number.isFinite(vp.scale)
        ? { x: vp.x, y: vp.y, scale: clampPanoramaScale(vp.scale) }
        : null;

    const collapsedIds = Array.isArray(parsed.collapsedIds)
      ? parsed.collapsedIds.filter((id): id is string => typeof id === 'string')
      : [];

    const manualOffsets: Record<string, ManualNodeOffset> = {};
    if (parsed.manualOffsets && typeof parsed.manualOffsets === 'object') {
      for (const [id, off] of Object.entries(parsed.manualOffsets)) {
        if (
          off &&
          typeof off.dx === 'number' &&
          Number.isFinite(off.dx) &&
          typeof off.dy === 'number' &&
          Number.isFinite(off.dy)
        ) {
          manualOffsets[id] = { dx: off.dx, dy: off.dy };
        }
      }
    }

    return { viewport, collapsedIds, manualOffsets };
  } catch {
    return empty;
  }
}

export function savePanoramaTreeState(treeId: string, state: PersistedPanoramaTreeState): void {
  if (typeof localStorage === 'undefined' || !treeId) return;
  try {
    localStorage.setItem(keyFor(treeId), JSON.stringify(state));
  } catch {
    // 忽略存储空间不足等异常，不影响画布交互
  }
}

export function clearPanoramaTreeState(treeId: string): void {
  if (typeof localStorage === 'undefined' || !treeId) return;
  try {
    localStorage.removeItem(keyFor(treeId));
  } catch {
    // noop
  }
}
