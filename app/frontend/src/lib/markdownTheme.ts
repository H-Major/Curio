export type MarkdownThemeId = 'codex' | 'paper' | 'ocean' | 'kanagawa';

export interface MarkdownThemeOption {
  id: MarkdownThemeId;
  label: string;
  description: string;
  shikiLightTheme: string;
  shikiDarkTheme: string;
}

export const MARKDOWN_THEMES: readonly MarkdownThemeOption[] = [
  {
    id: 'paper',
    label: '极简纸感',
    description: '素雅墨纸色调，还原纯粹静读质感（默认）',
    shikiLightTheme: 'github-light',
    shikiDarkTheme: 'github-dark',
  },
  {
    id: 'kanagawa',
    label: '浮世清川',
    description: 'Kanagawa 浮世绘暖纸色调，靛蓝、青瓷、抹茶与浅赭温润平衡',
    shikiLightTheme: 'kanagawa-lotus',
    shikiDarkTheme: 'kanagawa-wave',
  },
  {
    id: 'codex',
    label: 'Codex 彩韵',
    description: '低饱和柔彩层次，兼顾区分度与静读感',
    shikiLightTheme: 'vitesse-light',
    shikiDarkTheme: 'github-dark-dimmed',
  },
  {
    id: 'ocean',
    label: '晴岚青蓝',
    description: '温和青灰与松林调，适合长篇推导阅读',
    shikiLightTheme: 'everforest-light',
    shikiDarkTheme: 'everforest-dark',
  },
] as const;

export const DEFAULT_MARKDOWN_THEME: MarkdownThemeId = MARKDOWN_THEMES[0].id;

const MARKDOWN_THEME_MAP = new Map<MarkdownThemeId, MarkdownThemeOption>(
  MARKDOWN_THEMES.map((item) => [item.id, item]),
);

export function isMarkdownThemeId(value: unknown): value is MarkdownThemeId {
  return typeof value === 'string' && MARKDOWN_THEME_MAP.has(value as MarkdownThemeId);
}

export function getMarkdownThemeOption(id?: MarkdownThemeId | null): MarkdownThemeOption {
  if (id && MARKDOWN_THEME_MAP.has(id)) {
    return MARKDOWN_THEME_MAP.get(id)!;
  }
  return MARKDOWN_THEME_MAP.get(DEFAULT_MARKDOWN_THEME)!;
}
