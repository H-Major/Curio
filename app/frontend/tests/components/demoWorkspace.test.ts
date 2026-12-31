/// <reference types="vitest/jsdom" />
import { mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import FeatureShowcase from '@/components/intro/FeatureShowcase.vue';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import { frontend, backend, exchange } from '@/components/intro/conversation';
import { experienceKey } from '@/lib/experience';
import { downloadRelease } from '@/lib/projectLinks';

it('单栏动画同步展示两台设备上的消息往返和测试结果，离开后可重播', async () => {
  vi.useFakeTimers();
  const preview = mount(WorkspacePreview, { props: { sceneActive: false } });
  const desktop = () => preview.get('.computer');
  const phone = () => preview.get('.handset');
  try {
    expect(preview.get('[data-scene]').attributes('inert')).toBeDefined();
    expect(preview.findAll('.pane')).toHaveLength(2);
    expect(desktop().text()).toContain(frontend.result);
    expect(desktop().get('[data-session-note="sent"]').find('[data-model-icon="chatgpt"]').exists()).toBe(true);
    expect(desktop().get('[data-session-note="received"]').text()).toContain('来自');
    expect(phone().get('[data-session-note="received"]').find('[data-model-icon="gemini"]').exists()).toBe(true);
    const icons = desktop()
      .findAll('aside [data-model-icon]')
      .map((icon) => icon.attributes('data-model-icon'));
    expect(icons).toEqual(expect.arrayContaining(['gemini', 'chatgpt', 'deepseek']));
    expect(phone().text()).toContain(backend.title);
    expect(desktop().get('.composer-surface').text()).toContain('Medium');
    expect(phone().get('.composer-surface').text()).toContain('High');
    await preview.setProps({ sceneActive: true });
    expect(phone().text()).toContain(frontend.question);
    const seen = new Set<string>();
    for (let i = 0; i < 100 && !seen.has('closed'); i++) {
      await vi.advanceTimersByTimeAsync(300);
      if (preview.find('.drag-label').exists()) seen.add('drag');
      if (phone().find('.device-menu').exists()) seen.add('menu');
      if (desktop().find('.unread').exists()) seen.add('unread');
      if (phone().text().includes(backend.question)) {
        expect(desktop().find('.unread').exists()).toBe(false);
        expect(desktop().text()).toContain(exchange[1]);
        expect(phone().text()).toContain(exchange[0]);
        seen.add('reply');
      }
      if (desktop().text().includes('new URLSearchParams')) seen.add('code');
      if (seen.has('code') && !desktop().find('.tools').exists()) seen.add('closed');
    }
    expect([...seen]).toEqual(['drag', 'menu', 'unread', 'reply', 'code', 'closed']);
    expect(desktop().text()).toContain(frontend.result);
    expect(phone().find('.hosts').exists()).toBe(false);
    expect(desktop().find('.sidebar-settings').exists()).toBe(true);
    await preview.setProps({ sceneActive: false });
    await preview.setProps({ sceneActive: true });
    expect(desktop().text()).not.toContain(exchange[0]);
  } finally {
    preview.unmount();
    vi.useRealTimers();
  }
});

it.each([
  ['https://chat.curio.net.cn/', 'https://relay.curio.net.cn/connect'],
  ['http://chat.curio.net.cn:8080/', 'https://relay.curio.net.cn/connect'],
  ['https://self-hosted.example:8443/', '/connect'],
  ['https://chat.curio.net.cn.example/', '/connect'],
])('介绍页按域名选择连接入口，切换语言不改变目标 %s', async (url, expected) => {
  const original = location.href;
  jsdom.reconfigure({ url });
  try {
    const page = mount(IntroductionPage, { props: { portal: true } });
    try {
      const targets = () => page.findAll('.hero a.action').map((link) => link.attributes('href'));
      expect(targets()).toEqual(['#download', expected]);
      await page.get('header button').trigger('click');
      expect(targets()).toEqual(['#download', expected]);
    } finally {
      page.unmount();
      localStorage.removeItem('curio.intro.language');
    }
  } finally {
    jsdom.reconfigure({ url: original });
  }
});

it('中转站页眉和六个下载入口共用服务端确认的正式版，切换语言保留链接和展开状态', async () => {
  const title = document.createElement('title');
  title.dataset.curioRelease = '8.1.10';
  document.head.append(title);
  const page = mount(IntroductionPage, { props: { portal: true } });
  try {
    expect(page.attributes('lang')).toBe('en');
    const affiliation = [
      'College of Computer Science and Technology',
      'Nanjing University of Aeronautics and Astronautics',
    ].join('\n');
    expect(page.findAll('address p').map((line) => line.text())).toEqual([
      affiliation,
      affiliation,
    ]);
    expect(page.get('.masthead').text()).toContain('v8.1.10');
    expect(page.get('#download .subtitle').text()).toMatch(/v8\.1\.10\s*Stable/);
    const links = page.findAll('#download a');
    expect(links).toHaveLength(6);
    for (const link of links) {
      expect(link.attributes('href')).toContain('/releases/download/v8.1.10/Curio-8.1.10-');
    }
    const faq = page.get('details').element as HTMLDetailsElement;
    faq.open = true;
    const toggle = page.get('header button');
    const targets = links.map((link) => link.attributes('href'));
    await toggle.trigger('click');
    expect(page.attributes('lang')).toBe('zh-CN');
    expect(page.get('#download .subtitle').text()).toContain('正式版');
    expect(page.findAll('#download a').map((link) => link.attributes('href'))).toEqual(targets);
    expect(page.get('details').element).toBe(faq);
    expect(faq.open).toBe(true);
    await toggle.trigger('click');
    expect(page.attributes('lang')).toBe('en');
  } finally {
    localStorage.removeItem('curio.intro.language');
    page.unmount();
    title.remove();
  }
});

it('介绍页在普通与体验模式下均独立渲染且对齐当前能力', async ({ onTestFinished }) => {
  localStorage.setItem('curio.intro.language', 'zh-CN');
  onTestFinished(() => localStorage.removeItem('curio.intro.language'));
  const guide = 'https://github.com/H-Major/Curio#快速开始';
  const normal = mount(IntroductionPage);
  try {
    expect(normal.get('.masthead .action[href="#download"]').text()).toBe('下载');
    expect(normal.find('header a[href="/app"]').exists()).toBe(false);
    expect(normal.get('.hero').text()).toContain('个人 AI 工作台');
    expect(normal.get('.hero').text()).toContain('桌面端');
    expect(normal.text()).not.toMatch(/普通用户|多用户模式|多用户系统|体验模式|体验链接|体验区/);
    const download = normal.get('#download');
    const platforms = download.findAll('li');
    expect(platforms.map((row) => row.get('h3').text())).toEqual(['Windows', 'macOS', 'Linux']);
    expect(platforms.map((row) => row.findAll('a').map((link) => link.text()))).toEqual([
      [expect.stringMatching(/\.exe.*推荐/), expect.stringContaining('ZIP')],
      ['.dmg'],
      ['.deb', 'AppImage', 'tar.gz'],
    ]);
    const { version, prerelease } = downloadRelease;
    expect(download.text()).toContain(`v${version}`);
    expect(download.get('.subtitle span').text()).toBe(prerelease ? '预发布' : '正式版');
    const base = `https://github.com/H-Major/Curio/releases/download/v${version}/Curio-${version}`;
    expect(download.findAll('a').map((link) => link.attributes('href'))).toEqual([
      `${base}-windows-x64-setup.exe`,
      `${base}-windows-x64-portable.zip`,
      `${base}-macos-arm64.dmg`,
      `${base}-linux-amd64.deb`,
      `${base}-linux-x86_64.AppImage`,
      `${base}-linux-x86_64.tar.gz`,
    ]);
    expect(download.text()).toMatch(/Windows.*更多信息.*仍要运行/);
    expect(download.text()).toMatch(/macOS.*DMG.*应用程序/);
    expect(normal.get(`footer a[href="${guide}"]`).attributes('target')).toBe('_blank');
    for (const area of ['.hero', 'footer']) {
      expect(normal.get(area + ' a[href="#download"]').text()).toBe('下载体验Curio');
      expect(normal.get(area + ' address a').attributes('href')).toBe('https://github.com/H-Major');
    }
    expect(normal.text()).toContain('不止聊天');
    const menu = normal.get('#harnesses figure');
    const names = [
      'Codex',
      'OpenCode',
      'Antigravity',
      'WorkBuddy Code CN',
      'DeepSeek Harness',
    ];
    for (const list of [normal.get('#harnesses .harness-list'), menu.get('ul')]) {
      expect(list.findAll('li').map((item) => item.text())).toEqual(names);
      expect(list.findAll('.harness-mono')).toHaveLength(names.length);
    }
    expect(menu.find('[aria-label="思考强度"]').exists()).toBe(true);
    expect(menu.text()).toContain('High');
    expect(normal.find('#feature-demo').exists()).toBe(false);
    expect(normal.text()).toContain('在本机目录中工作');
    expect(normal.get('#feature-directory').text()).toContain('search-ui·search-ui');
    expect(normal.get('#feature-directory').text()).toContain('改动文件');
    expect(normal.get('#feature-directory').text()).toContain('Windows');
    expect(normal.get('#feature-directory').text()).not.toContain('执行详情');
    expect(normal.get('#feature-run-details').text()).toContain('执行详情');
    expect(normal.get('#feature-guidance').text()).toContain('排队与引导');
    expect(normal.text()).not.toContain('独显');
    expect(normal.findAll('.showcase-row').map((row) => row.attributes('id'))).toEqual([
      'feature-editor',
      'feature-terminal',
      'feature-guidance',
      'feature-voice',
      'feature-directory',
      'feature-run-details',
      'feature-git',
      'feature-materials',
    ]);
    // 文件系统卡片直接展示可交互 Markdown，可勾选任务并保存到预览状态
    await vi.dynamicImportSettled();
    const editorCard = normal.get('#feature-editor');
    expect(editorCard.text()).toContain('可交互 Markdown');
    expect(editorCard.text()).not.toContain('在浏览器里编辑代码');
    const mdCheckbox = editorCard.get('[aria-label="可交互 Markdown 演示"] input[type="checkbox"]');
    const mdSave = editorCard.get('[aria-label="可交互 Markdown 演示"] button[aria-label="保存"]');
    expect(mdSave.attributes('disabled')).toBeDefined();
    await mdCheckbox.setValue(false);
    expect(mdSave.attributes('disabled')).toBeUndefined();
    await mdSave.trigger('click');
    expect(mdSave.attributes('disabled')).toBeDefined();
    expect(normal.find('#feature-branches').exists()).toBe(false);
    expect(normal.text()).toContain('文件系统 / 文本编辑器');
    expect(normal.text()).toContain('交互终端');
    expect(normal.text()).toContain('本地语音输入');
    expect(normal.text()).toContain('除了浏览器，有桌面客户端吗？');
    expect(normal.findAll('main > section').map((section) => section.attributes('id'))).toEqual([
      undefined,
      'preview',
      'harnesses',
      'capabilities',
      'access',
      'download',
      'faq',
    ]);
    expect(normal.findAll('header nav a').map((link) => link.attributes('href'))).toEqual([
      '#overview',
      '#preview',
      '#harnesses',
      '#capabilities',
      '#access',
      '#download',
      '#faq',
    ]);
    expect(normal.find('.screen.desktop').exists()).toBe(true);
    expect(normal.find('.screen.phone').exists()).toBe(true);
    expect(normal.get('#access').text()).toContain('远程连接');
    expect(normal.get('#access').text()).toContain('邀请码注册');
    expect(normal.get('#access').text()).not.toContain('300 毫秒');
    expect(normal.get('#access').text()).not.toContain('demo@example.com');

    expect(normal.find('#capabilities a[href="#preview"]').exists()).toBe(false);
  } finally {
    normal.unmount();
  }

  const enter = vi.fn();
  const demo = mount(IntroductionPage, {
    global: {
      provide: {
        [experienceKey as symbol]: { busy: false, message: '', enter },
      },
    },
  });
  try {
    expect(demo.get('.masthead .action[href="#download"]').text()).toBe('下载');
    expect(demo.findAll('.masthead button').map((button) => button.text())).toEqual(['EN']);
    expect(demo.get('footer a[href="#download"]').text()).toBe('下载体验Curio');
    const start = demo.get<HTMLButtonElement>('.hero button');
    expect(start.text()).toBe('立即体验Curio');
    expect(demo.get(`footer a[href="${guide}"]`).attributes('rel')).toContain('noreferrer');
    expect(enter).not.toHaveBeenCalled();
    start.element.click();
    expect(enter).toHaveBeenCalledOnce();
    expect(demo.text()).toContain('体验内容会和谁共享？');
    expect(demo.text()).not.toContain('登录 / 注册');
  } finally {
    demo.unmount();
  }
});

it('介绍页可交互 Markdown 预览支持勾选保存、还原与源码切换', async () => {
  const wrapper = mount(FeatureShowcase);
  try {
    await vi.dynamicImportSettled();
    const region = wrapper.get('[aria-label="可交互 Markdown 演示"]');
    expect(region.attributes('data-markdown-theme-swatch')).toBe('kanagawa');
    expect(region.find('table').exists()).toBe(true);
    expect(region.find('[role="status"]').exists()).toBe(false);

    const save = () => region.get('button[aria-label="保存"]');
    expect(save().attributes('disabled')).toBeDefined();

    const boxes = () => region.findAll<HTMLInputElement>('input[type="checkbox"]');
    expect(boxes()).toHaveLength(3);
    await boxes()[1].setValue(true);
    expect(save().attributes('disabled')).toBeUndefined();

    await region.get('button[aria-label="还原示例内容"]').trigger('click');
    expect(save().attributes('disabled')).toBeDefined();
    expect(boxes()[1].element.checked).toBe(false);

    await boxes()[1].setValue(true);
    await region.get('button[aria-label="查看源码"]').trigger('click');
    expect(region.get('textarea[aria-label="编辑 README.md"]').isVisible()).toBe(true);
    await region.get('button[aria-label="查看 Markdown 预览"]').trigger('click');
    await save().trigger('click');
    expect(save().attributes('disabled')).toBeDefined();
    expect(boxes()[1].element.checked).toBe(true);
  } finally {
    wrapper.unmount();
  }
});
