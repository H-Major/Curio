import {
  type ManualNodeOffset,
  type PanoramaViewport,
  clampPanoramaScale,
} from '@/engine/panoramaLayout';
import { type DevicePreferences, useDevicePreferences, validId } from './devicePreferences';

const STORAGE_PREFIX = 'curiotree.panorama.v1.';

export interface PersistedPanoramaTreeState {
  viewport: PanoramaViewport | null;
  collapsedIds: string[];
  manualOffsets: Record<string, ManualNodeOffset>;
}

function parse(raw: string, ids?: ReadonlySet<string>): PersistedPanoramaTreeState {
  const parsed = JSON.parse(raw) as Partial<PersistedPanoramaTreeState>;
  const point = (value: unknown): value is number =>
    typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 1e7;
  const vp = parsed.viewport;
  const viewport =
    vp && point(vp.x) && point(vp.y) && point(vp.scale)
      ? { x: vp.x, y: vp.y, scale: clampPanoramaScale(vp.scale) }
      : null;
  const known = (id: unknown): id is string =>
    typeof id === 'string' && (ids ? validId(id) && ids.has(id) : id !== '__proto__');
  const collapsedIds = Array.isArray(parsed.collapsedIds) ? parsed.collapsedIds.filter(known) : [];
  const manualOffsets: Record<string, ManualNodeOffset> = {};
  for (const [id, off] of Object.entries(parsed.manualOffsets ?? {}))
    if (known(id) && off && point(off.dx) && point(off.dy))
      manualOffsets[id] = { dx: off.dx, dy: off.dy };
  return { viewport, collapsedIds, manualOffsets };
}

export function loadPanoramaTreeState(
  treeId: string,
  legacy?: string,
  device: DevicePreferences = useDevicePreferences(),
  ids?: ReadonlySet<string>,
): PersistedPanoramaTreeState {
  const empty = { viewport: null, collapsedIds: [], manualOffsets: {} };
  if (!treeId || (!device.legacy && !ids?.size)) return empty;
  const key = STORAGE_PREFIX + treeId;
  try {
    const stored = device.read(key);
    if (stored !== null) return parse(stored, ids);
    if (!legacy || legacy === treeId) return empty;
    const prior = STORAGE_PREFIX + legacy;
    if (device.legacy) {
      const raw = device.read(prior);
      if (!raw) return empty;
      const value = parse(raw);
      if (device.write(key, JSON.stringify(value))) device.write(prior, null);
      return value;
    }
    if (!validId(legacy)) return empty;
    for (const old of [...device.candidates(STORAGE_PREFIX, '.' + legacy), prior]) {
      const raw = device.previous(old);
      if (!raw) continue;
      const value = parse(raw, ids);
      if (!value.viewport && !value.collapsedIds.length && !Object.keys(value.manualOffsets).length)
        continue;
      device.migrate(key, old, raw, JSON.stringify(value));
      return value;
    }
  } catch {
    /* Ignore damaged positions. */
  }
  return empty;
}

export function savePanoramaTreeState(
  treeId: string,
  state: PersistedPanoramaTreeState,
  device: DevicePreferences = useDevicePreferences(),
  ids?: ReadonlySet<string>,
): void {
  if (!treeId || (!device.legacy && !ids?.size)) return;
  device.write(STORAGE_PREFIX + treeId, JSON.stringify(parse(JSON.stringify(state), ids)));
}

export function clearPanoramaTreeState(treeId: string): void {
  if (treeId) useDevicePreferences().write(STORAGE_PREFIX + treeId, null);
}
