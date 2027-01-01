import { mobileViewport } from '../mobileViewport';
import { workspacePinia } from '../workspaceAccount';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import AppShell from '@/components/layout/AppShell.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import { contrastRatio, deriveCustomAccentTokens, normalizeHexColor } from '@/lib/accentTheme';
import { formatAppVersion } from '@/lib/appVersion';
import { useSettingsStore } from '@/stores';

afterEach(() => {
  vi.unstubAllGlobals();
});
beforeEach(() => {
  localStorage.clear();
  document.documentElement.classList.remove('dark');
  document.documentElement.removeAttribute('data-accent');
  document.documentElement.removeAttribute('style');
  setActivePinia(workspacePinia());
});

describe('Curio branding', () => {
  const frontendRoot = resolve(__dirname, '../..');
  const svg = readFileSync(resolve(frontendRoot, 'public/favicon.svg'), 'utf-8');

  it('uses a versioned, self-contained Curio icon without theme color variables', () => {
    const html = readFileSync(resolve(frontendRoot, 'index.html'), 'utf-8');

    const revision = createHash('sha256').update(svg).digest('hex').slice(0, 8);
    expect(html).toContain(`href="/favicon.svg?v=${revision}"`);
    expect(svg).toMatch(/<image\b[^>]*href="data:image\/jpeg;base64,[A-Za-z0-9+/=]+"/);
    expect(svg).not.toMatch(/var\(--|currentColor/i);
  });

  it('formats the version with a single v prefix', () => {
    expect(formatAppVersion('0.2.0')).toBe('v0.2.0');
    expect(formatAppVersion('v0.2.0')).toBe('v0.2.0');
  });

  it('shows only the Curio wordmark in desktop and mobile sidebar headers', () => {
    for (const width of [1280, 640]) {
      if (width === 640) mobileViewport(width);
      else vi.stubGlobal('innerWidth', width);
      const wrapper = mount(AppShell, {
        props: { mobileDrawerOpen: width === 640 },
        global: { stubs: { Teleport: true } },
      });
      const header = wrapper.get('[data-testid="brand-name"]').element.parentElement!;
      expect(header.textContent?.trim()).toBe('Curio');
      expect(header.querySelector('img')).toBeNull();
      wrapper.unmount();
    }
  });
});

describe('外观偏好', () => {
  it('persists custom font size, chat width, and theme across reload', () => {
    const store1 = useSettingsStore();
    expect(store1.localPrefs.theme).toBe('dark');
    store1.setTheme('light');
    store1.setFontSize(18);
    store1.setChatWidth(1040);
    store1.setSendShortcut('ctrl_enter');

    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(document.documentElement.style.getPropertyValue('--reading-font-size')).toBe('18px');
    expect(document.documentElement.style.getPropertyValue('--reading-max-width')).toBe('1040px');

    // 模拟刷新重启（新建 Pinia 实例重新读取 localStorage）
    setActivePinia(workspacePinia());
    const store2 = useSettingsStore();
    expect(store2.localPrefs.theme).toBe('light');
    expect(store2.localPrefs.fontSize).toBe(18);
    expect(store2.localPrefs.chatWidth).toBe(1040);
    expect(store2.localPrefs.sendShortcut).toBe('ctrl_enter');

    store2.resetLocalPreferences();
    expect(store2.localPrefs.theme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(store2.localPrefs.fontSize).toBe(16);
    expect(store2.localPrefs.chatWidth).toBe(768);
    expect(store2.localPrefs.sendShortcut).toBe('enter');
  });

  it('persists preset and custom accent colors across reload and resets to ocean blue', () => {
    const store1 = useSettingsStore();
    expect(store1.localPrefs.accentColor).toBe('ocean');

    store1.setAccentColor('neutral');
    setActivePinia(workspacePinia());
    const neutral = useSettingsStore();
    expect(neutral.localPrefs.accentColor).toBe('neutral');
    neutral.setAccentColor('terracotta');
    expect(document.documentElement.getAttribute('data-accent')).toBe('terracotta');
    expect(document.documentElement.style.getPropertyValue('--accent-primary')).toBe('');

    setActivePinia(workspacePinia());
    const store2 = useSettingsStore();
    expect(store2.localPrefs.accentColor).toBe('terracotta');

    expect(store2.setCustomAccentColor('not-a-color')).toBe(false);
    expect(store2.setCustomAccentColor('#2563eb')).toBe(true);
    expect(store2.localPrefs.accentColor).toBe('custom');
    expect(store2.localPrefs.customAccentColor).toBe('#2563EB');
    expect(document.documentElement.getAttribute('data-accent')).toBe('custom');
    expect(document.documentElement.style.getPropertyValue('--accent-primary')).toMatch(
      /^#[0-9A-F]{6}$/,
    );

    // 切换深色模式时自动重算适配深底的主题色
    store2.setTheme('dark');
    const darkPrimary = document.documentElement.style.getPropertyValue('--accent-primary');
    expect(contrastRatio(darkPrimary, '#303030')).toBeGreaterThanOrEqual(4.5);

    // 恢复默认后回到静谧蓝并清空内联变量覆写
    store2.resetLocalPreferences();
    expect(store2.localPrefs.accentColor).toBe('ocean');
    expect(document.documentElement.getAttribute('data-accent')).toBe('ocean');
    expect(document.documentElement.style.getPropertyValue('--accent-primary')).toBe('');
  });

  it('derives contrast-safe custom accent tokens for extreme light and dark colors', () => {
    expect(normalizeHexColor('abc')).toBe('#AABBCC');
    expect(normalizeHexColor(' #0d9488 ')).toBe('#0D9488');
    expect(normalizeHexColor('#12345')).toBeNull();

    // 极亮黄在浅底上自动压暗保证对比度
    const yellowLight = deriveCustomAccentTokens('#FACC15', 'light');
    expect(contrastRatio(yellowLight['--accent-primary'], '#F9F9F9')).toBeGreaterThanOrEqual(4.5);

    // 极暗色在深底上自动提亮保证对比度
    const darkOnDark = deriveCustomAccentTokens('#111827', 'dark');
    expect(contrastRatio(darkOnDark['--accent-primary'], '#303030')).toBeGreaterThanOrEqual(4.5);
  });

  it('SettingsModal appearance tab lets user switch dot-only accent presets and custom accent colors', async () => {
    const store = useSettingsStore();
    const wrapper = mount(SettingsModal, {
      props: { open: true },
      global: { stubs: { Teleport: true } },
    });

    const forestBtn = wrapper.get('[data-testid="accent-preset-forest"]');
    // 设置中的默认选项均排在首位，主题模式为深色，主题色为静谧蓝。
    expect(
      wrapper.findAll('[data-testid^="theme-mode-"]').map((el) => el.attributes('data-testid')),
    ).toEqual(['theme-mode-dark', 'theme-mode-light', 'theme-mode-system']);
    expect(
      wrapper.findAll('[data-testid^="accent-preset-"]').map((el) => el.attributes('data-testid')),
    ).toEqual([
      'accent-preset-ocean',
      'accent-preset-neutral',
      'accent-preset-terracotta',
      'accent-preset-forest',
      'accent-preset-indigo',
      'accent-preset-rose',
      'accent-preset-amber',
    ]);
    // 主题色预设为纯颜色点，不渲染名称文字；主题色/阅读字号/对话区宽度下方不展示文字解释
    expect(forestBtn.text().trim()).toBe('');
    expect(wrapper.find('[data-testid="active-accent-label"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('同步应用于主操作按钮');
    expect(wrapper.text()).not.toContain('正文行高保持 1.7 纸感阅读比例');
    expect(wrapper.text()).not.toContain('不会超出当前主区可用宽度');

    await forestBtn.trigger('click');
    await flushPromises();
    expect(store.localPrefs.accentColor).toBe('forest');
    expect(wrapper.get('[data-testid="accent-preset-forest"]').attributes('aria-pressed')).toBe(
      'true',
    );
    expect(document.documentElement.getAttribute('data-accent')).toBe('forest');
    expect(forestBtn.classes()).toContain('bg-[var(--accent-primary)]');
    expect(wrapper.get('[data-testid="theme-mode-dark"]').classes()).toContain(
      'bg-[var(--control-selected)]',
    );
    expect(wrapper.get('[aria-label="阅读字号数值"]').classes()).toContain(
      'text-[var(--accent-primary)]',
    );

    const hexInput = wrapper.get('[data-testid="custom-accent-hex"]');
    await hexInput.setValue('#0D9488');
    expect(store.localPrefs.accentColor).toBe('custom');
    expect(store.localPrefs.customAccentColor).toBe('#0D9488');
    expect(store.activeAccentLabel).toBe('自定义 #0D9488');

    wrapper.unmount();
  });

  it('Markdown 主题切换、刷新保留和恢复默认', async () => {
    document.documentElement.removeAttribute('data-markdown-theme');
    const store = useSettingsStore();
    expect(store.localPrefs.markdownTheme).toBe('paper');

    const wrapper = mount(SettingsModal, {
      props: { open: true },
      global: { stubs: { Teleport: true } },
    });

    expect(wrapper.get('[data-testid="markdown-theme-paper"]').attributes('aria-pressed')).toBe(
      'true',
    );
    expect(
      wrapper
        .findAll('[data-testid^="markdown-theme-"]:not([data-testid^="markdown-theme-palette-"])')
        .map((el) => el.attributes('data-testid')),
    ).toEqual([
      'markdown-theme-paper',
      'markdown-theme-kanagawa',
      'markdown-theme-codex',
      'markdown-theme-ocean',
    ]);
    expect(wrapper.findAll('[data-testid="markdown-theme-palette-kanagawa"] > span')).toHaveLength(
      9,
    );

    await wrapper.get('[data-testid="markdown-theme-codex"]').trigger('click');
    expect(store.localPrefs.markdownTheme).toBe('codex');
    expect(wrapper.get('[data-testid="markdown-theme-codex"]').attributes('aria-pressed')).toBe(
      'true',
    );
    expect(document.documentElement.getAttribute('data-markdown-theme')).toBe('codex');
    expect(wrapper.findAll('[data-testid="markdown-theme-palette-codex"] > span')).toHaveLength(9);

    await wrapper.get('[data-testid="markdown-theme-ocean"]').trigger('click');
    expect(store.localPrefs.markdownTheme).toBe('ocean');
    expect(wrapper.get('[data-testid="markdown-theme-ocean"]').attributes('aria-pressed')).toBe(
      'true',
    );
    expect(document.documentElement.getAttribute('data-markdown-theme')).toBe('ocean');

    await wrapper.get('[data-testid="markdown-theme-kanagawa"]').trigger('click');
    wrapper.unmount();
    setActivePinia(workspacePinia());
    const restored = useSettingsStore();
    expect(restored.localPrefs.markdownTheme).toBe('kanagawa');
    restored.resetLocalPreferences();
    expect(restored.localPrefs.markdownTheme).toBe('paper');
    expect(document.documentElement.getAttribute('data-markdown-theme')).toBe('paper');
  });
});
