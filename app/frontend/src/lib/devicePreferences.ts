import { useAuthStore } from '@/stores/auth';
import type { SessionView } from '@/types/auth';
import { isAccentColorPreference, normalizeHexColor } from './accentTheme';
import { isMarkdownThemeId } from './markdownTheme';

export const uiKey = 'curiotree.ui.prefs.v1';
export const sidebarWidthKey = 'curiotree.sidebar.width';
export const sidebarCollapsedKey = 'curiotree.sidebar.collapsed';
export const splitKey = 'curiotree.dual.splitRatio';
const portable = [uiKey, sidebarWidthKey, sidebarCollapsedKey, splitKey];
const devices = new WeakMap<ReturnType<typeof useAuthStore>, DevicePreferences>();

export function validId(id: unknown): id is string {
  return typeof id === 'string' && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(id);
}

function clean(key: string, raw: string): string | null {
  if (raw.length > 4096) return null;
  if (key === sidebarCollapsedKey) return /^(true|false)$/.test(raw) ? raw : null;
  if (key === sidebarWidthKey || key === splitKey) {
    const n = Number(raw);
    const [min, max] = key === sidebarWidthKey ? [240, 420] : [30, 70];
    return Number.isFinite(n) && min <= n && n <= max ? String(n) : null;
  }
  if (key !== uiKey) return null;
  const fields: Record<string, unknown> = JSON.parse(raw);
  const safe: Record<string, unknown> = {};
  if (['system', 'light', 'dark'].some((v) => v === fields.theme)) safe.theme = fields.theme;
  if (isAccentColorPreference(fields.accentColor)) safe.accentColor = fields.accentColor;
  const hex =
    typeof fields.customAccentColor === 'string' && normalizeHexColor(fields.customAccentColor);
  if (hex) safe.customAccentColor = hex;
  if (isMarkdownThemeId(fields.markdownTheme)) safe.markdownTheme = fields.markdownTheme;
  const { fontSize, chatWidth, sendShortcut, workspaceViewMode, materialsDrawerOpen } = fields;
  if (
    typeof fontSize === 'number' &&
    Number.isInteger(fontSize) &&
    fontSize >= 12 &&
    fontSize <= 22
  )
    safe.fontSize = fontSize;
  if (
    typeof chatWidth === 'number' &&
    Number.isInteger(chatWidth) &&
    chatWidth >= 560 &&
    chatWidth <= 1200
  )
    safe.chatWidth = chatWidth;
  if (sendShortcut === 'enter' || sendShortcut === 'ctrl_enter') safe.sendShortcut = sendShortcut;
  if (workspaceViewMode === 'single' || workspaceViewMode === 'dual')
    safe.workspaceViewMode = workspaceViewMode;
  if (typeof materialsDrawerOpen === 'boolean') safe.materialsDrawerOpen = materialsDrawerOpen;
  return Object.keys(safe).length ? JSON.stringify(safe) : null;
}

/** One short-lived binding per mounted account. Refresh keeps the same session ID. */
export function bindDevice(current: () => SessionView | null, mock = false) {
  const initial = current();
  let account = initial?.state === 'authenticated' ? { ...initial.user } : null;
  let session = initial?.state === 'authenticated' ? initial.session.id : null;
  const admin = account?.role === 'admin';
  const legacy = mock && !initial;
  let prefix = account ? 'curiotree.account.' + encodeURIComponent(account.id) + '.' : '';
  let retired = false;
  let oldKeys: string[] | undefined;

  function live() {
    if (retired) return false;
    const now = current();
    if (legacy) return now == null;
    // A store may be created during bootstrap. Bind once, on the first
    // authenticated read, and never adopt a replacement account or session.
    if (!account && now?.state === 'authenticated') {
      account = { ...now.user };
      session = now.session.id;
      prefix = 'curiotree.account.' + encodeURIComponent(account.id) + '.';
    }
    return (
      !!account &&
      now?.state === 'authenticated' &&
      now.session.id === session &&
      now.user.id === account.id &&
      now.user.role === account.role
    );
  }
  const scoped = (key: string) => (prefix ? prefix + key.replace(/^curiotree\./, '') : key);
  function read(key: string) {
    if (!live()) return null;
    try {
      return localStorage.getItem(scoped(key));
    } catch {
      return null;
    }
  }
  function write(key: string, value: string | null) {
    if (!live()) return false;
    try {
      if (value == null) localStorage.removeItem(scoped(key));
      else localStorage.setItem(scoped(key), value);
      return read(key) === value;
    } catch {
      return false;
    }
  }
  function candidates(base: string, suffix = '') {
    if (!admin || !live()) return [];
    try {
      oldKeys ??= Object.keys(localStorage).filter((k) => k.startsWith('curiotree.'));
      return oldKeys.filter(
        (k) =>
          k.startsWith(base) &&
          k.endsWith(suffix) &&
          validId(k.slice(base.length, k.length - suffix.length)),
      );
    } catch {
      return [];
    }
  }
  function previous(key: string) {
    if (!admin || !live() || !key.startsWith('curiotree.') || key.startsWith('curiotree.account.'))
      return null;
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  }
  function migrate(key: string, prior: string, original: string, safe: string) {
    if (!admin || !live() || read(key) !== null || previous(prior) !== original) return;
    if (write(key, safe) && previous(prior) === original) {
      try {
        localStorage.removeItem(prior);
      } catch {
        /* The validated copy is already durable. */
      }
    }
  }
  function preference(key: string) {
    const stored = read(key);
    if (stored !== null || !admin) return stored;
    const raw = previous(key);
    if (raw === null) return null;
    try {
      const normalized = clean(key, raw);
      if (normalized !== null) migrate(key, key, raw, normalized);
      return normalized;
    } catch {
      return null;
    }
  }
  function importFile(text: string) {
    if (!admin || !live() || text.length > 16384) throw new Error('无法读取这个文件');
    const bundle = JSON.parse(text);
    if (
      bundle.format !== 'curiotree-ui-v1' ||
      !bundle.values ||
      typeof bundle.values !== 'object' ||
      Object.keys(bundle).some((k) => k !== 'format' && k !== 'values')
    )
      throw new Error('文件格式不正确');
    const entries = Object.entries(bundle.values).map(([key, value]) => {
      if (!portable.includes(key) || typeof value !== 'string') throw new Error('文件里包含不支持的设置项');
      const safe = clean(key, value);
      if (!safe) throw new Error('文件里的设置值无效');
      return { key, safe };
    });
    if (!entries.length) throw new Error('文件里没有可导入的设置');
    let count = 0;
    for (const { key, safe } of entries) {
      if (preference(key) !== null) continue;
      if (!write(key, safe)) throw new Error('保存设置失败');
      count++;
    }
    return count;
  }
  return {
    admin,
    legacy,
    live,
    read,
    write,
    candidates,
    previous,
    migrate,
    preference,
    importFile,
    retire() {
      retired = true;
      oldKeys = undefined;
    },
  };
}

export type DevicePreferences = ReturnType<typeof bindDevice>;

export function useDevicePreferences(): DevicePreferences {
  const auth = useAuthStore();
  const mock = import.meta.env.MODE === 'test' || __RUN_MODE__ === 'mock';
  let binding = devices.get(auth);
  if (!binding) {
    binding = bindDevice(() => auth.view, mock);
    devices.set(auth, binding);
  }
  return binding;
}
