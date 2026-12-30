import { clamp } from './utils';

export type AccentPresetId = 'neutral' | 'terracotta' | 'forest' | 'ocean' | 'indigo' | 'rose' | 'amber';
export type AccentColorPreference = AccentPresetId | 'custom';

export interface AccentPresetOption {
  id: AccentPresetId;
  label: string;
}

export const ACCENT_PRESETS: readonly AccentPresetOption[] = [
  { id: 'ocean', label: '静谧蓝' },
  { id: 'neutral', label: '黑白' },
  { id: 'terracotta', label: '陶土橙' },
  { id: 'forest', label: '森林绿' },
  { id: 'indigo', label: '靛青紫' },
  { id: 'rose', label: '烟霞粉' },
  { id: 'amber', label: '琥珀金' },
] as const;

export const DEFAULT_ACCENT_COLOR: AccentColorPreference = ACCENT_PRESETS[0].id;
export const DEFAULT_CUSTOM_ACCENT_HEX = '#2E6B9E';

const ACCENT_PRESET_SET = new Set<string>(ACCENT_PRESETS.map((preset) => preset.id));

export const ACCENT_CSS_VARS = [
  '--accent-primary',
  '--accent-primary-hover',
  '--accent-primary-soft',
  '--accent-primary-foreground',
  '--anchor-line',
  '--anchor-line-overlap',
  '--anchor-tint-hover',
  '--anchor-flash',
] as const;

export type AccentCssVarName = (typeof ACCENT_CSS_VARS)[number];

export function isAccentColorPreference(value: unknown): value is AccentColorPreference {
  return typeof value === 'string' && (value === 'custom' || ACCENT_PRESET_SET.has(value));
}

export function normalizeHexColor(raw: string): string | null {
  const cleaned = raw.trim().replace(/^#/, '');
  if (/^[0-9a-fA-F]{3}$/.test(cleaned)) {
    const expanded = cleaned
      .split('')
      .map((ch) => ch + ch)
      .join('');
    return `#${expanded.toUpperCase()}`;
  }
  if (/^[0-9a-fA-F]{6}$/.test(cleaned)) {
    return `#${cleaned.toUpperCase()}`;
  }
  return null;
}

interface Rgb {
  r: number;
  g: number;
  b: number;
}

interface Hsl {
  h: number;
  s: number;
  l: number;
}

function hexToRgb(hex: string): Rgb {
  const value = parseInt(hex.slice(1), 16);
  return {
    r: (value >> 16) & 255,
    g: (value >> 8) & 255,
    b: value & 255,
  };
}

function rgbToHex({ r, g, b }: Rgb): string {
  const toPart = (n: number) => clamp(Math.round(n), 0, 255).toString(16).padStart(2, '0');
  return `#${toPart(r)}${toPart(g)}${toPart(b)}`.toUpperCase();
}

function rgbToHsl({ r, g, b }: Rgb): Hsl {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  const d = max - min;

  if (d === 0) return { h: 0, s: 0, l };

  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h = 0;
  if (max === rn) h = (gn - bn) / d + (gn < bn ? 6 : 0);
  else if (max === gn) h = (bn - rn) / d + 2;
  else h = (rn - gn) / d + 4;
  return { h: h * 60, s, l };
}

function hslToRgb({ h, s, l }: Hsl): Rgb {
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const hPrime = ((h % 360) + 360) % 360 / 60;
  const x = c * (1 - Math.abs((hPrime % 2) - 1));
  let r1 = 0;
  let g1 = 0;
  let b1 = 0;

  if (hPrime < 1) [r1, g1, b1] = [c, x, 0];
  else if (hPrime < 2) [r1, g1, b1] = [x, c, 0];
  else if (hPrime < 3) [r1, g1, b1] = [0, c, x];
  else if (hPrime < 4) [r1, g1, b1] = [0, x, c];
  else if (hPrime < 5) [r1, g1, b1] = [x, 0, c];
  else [r1, g1, b1] = [c, 0, x];

  const m = l - c / 2;
  return {
    r: Math.round((r1 + m) * 255),
    g: Math.round((g1 + m) * 255),
    b: Math.round((b1 + m) * 255),
  };
}

function relativeLuminance({ r, g, b }: Rgb): number {
  const toLinear = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
}

export function contrastRatio(hexA: string, hexB: string): number {
  const la = relativeLuminance(hexToRgb(hexA));
  const lb = relativeLuminance(hexToRgb(hexB));
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

function adjustForContrast(base: Hsl, bgHex: string, mode: 'light' | 'dark', minRatio: number): Hsl {
  let l = base.l;
  const step = mode === 'light' ? -0.02 : 0.02;
  for (let i = 0; i < 40; i += 1) {
    const candidateHex = rgbToHex(hslToRgb({ h: base.h, s: base.s, l }));
    if (contrastRatio(candidateHex, bgHex) >= minRatio) {
      return { h: base.h, s: base.s, l };
    }
    const nextL = clamp(l + step, 0.14, 0.88);
    if (nextL === l) break;
    l = nextL;
  }
  return { h: base.h, s: base.s, l };
}

/** Retain the chosen hue on the sidebar and on menu hover backgrounds. */
export function folderColor(raw?: string) {
  const hex = raw && normalizeHexColor(raw);
  if (!hex) return;
  const base = rgbToHsl(hexToRgb(hex));
  return {
    '--folder-light': rgbToHex(hslToRgb(adjustForContrast(base, '#EFEFEF', 'light', 3))),
    '--folder-dark': rgbToHex(hslToRgb(adjustForContrast(base, '#303030', 'dark', 3))),
  };
}

export function deriveCustomAccentTokens(
  rawHex: string,
  mode: 'light' | 'dark',
): Record<AccentCssVarName, string> {
  const safeHex = normalizeHexColor(rawHex) ?? DEFAULT_CUSTOM_ACCENT_HEX;
  const baseHsl = rgbToHsl(hexToRgb(safeHex));
  const bgHex = mode === 'dark' ? '#303030' : '#F9F9F9';

  const primaryHsl = adjustForContrast(baseHsl, bgHex, mode, 4.5);
  const primaryRgb = hslToRgb(primaryHsl);
  const primaryHex = rgbToHex(primaryRgb);

  const hoverHsl: Hsl = {
    h: primaryHsl.h,
    s: primaryHsl.s,
    l: clamp(primaryHsl.l + (mode === 'dark' ? 0.06 : -0.06), 0.12, 0.92),
  };
  const overlapHsl: Hsl = {
    h: primaryHsl.h,
    s: clamp(primaryHsl.s + 0.04, 0, 1),
    l: clamp(primaryHsl.l + (mode === 'dark' ? 0.1 : -0.1), 0.12, 0.92),
  };

  const lightFg = '#FFFFFF';
  const darkFg = '#0D0D0D';
  const foreground =
    contrastRatio(primaryHex, lightFg) >= contrastRatio(primaryHex, darkFg) ? lightFg : darkFg;

  const rgba = (alpha: number) => `rgba(${primaryRgb.r}, ${primaryRgb.g}, ${primaryRgb.b}, ${alpha})`;

  return {
    '--accent-primary': primaryHex,
    '--accent-primary-hover': rgbToHex(hslToRgb(hoverHsl)),
    '--accent-primary-soft': rgba(mode === 'dark' ? 0.16 : 0.12),
    '--accent-primary-foreground': foreground,
    '--anchor-line': primaryHex,
    '--anchor-line-overlap': rgbToHex(hslToRgb(overlapHsl)),
    '--anchor-tint-hover': rgba(mode === 'dark' ? 0.16 : 0.1),
    '--anchor-flash': rgba(mode === 'dark' ? 0.34 : 0.24),
  };
}

export function applyAccentToDom(
  root: HTMLElement,
  mode: 'light' | 'dark',
  accentColor: AccentColorPreference,
  customAccentHex: string,
): void {
  root.setAttribute('data-accent', accentColor);
  if (accentColor === 'custom') {
    const tokens = deriveCustomAccentTokens(customAccentHex, mode);
    for (const key of ACCENT_CSS_VARS) {
      root.style.setProperty(key, tokens[key]);
    }
    return;
  }

  for (const key of ACCENT_CSS_VARS) {
    root.style.removeProperty(key);
  }
}
