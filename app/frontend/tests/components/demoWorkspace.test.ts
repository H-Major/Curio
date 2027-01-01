/// <reference types="vitest/jsdom" />
import { mobileViewport } from '../mobileViewport';
import { mount } from '@vue/test-utils';
import { createPinia } from 'pinia';
import { expect, it, vi } from 'vitest';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import { frontend, backend, exchange, routeCheck } from '@/components/intro/conversation';
import { experienceKey } from '@/lib/experience';
import { downloadRelease } from '@/lib/projectLinks';

it('工作区演示切换设备会独立播放对应的单栏动画，离开后可重播', async () => {
  vi.useFakeTimers();
  const preview = mount(WorkspacePreview, {
    props: { sceneActive: false },
    global: { plugins: [createPinia()] },
  });
  const desktop = () => preview.get('.computer');
  const phone = () => preview.get('.handset');
  try {
    expect(preview.get('.computer').attributes('inert')).toBeDefined();
    expect(preview.findAll('.pane')).toHaveLength(1);
    const devices = preview.findAll('.device-switch button');
    expect(devices[0].attributes('aria-pressed')).toBe('true');
    expect(desktop().text()).toContain(frontend.result);
    const shared = desktop().get('[data-session-note="shared"]');
    expect(shared.text()).toContain(frontend.followUp);
    expect(shared.get('.identity').text()).toContain('Linux');
    expect(shared.attributes('aria-expanded')).toBe('false');
    expect(desktop().get('[data-session-note="sent"]').find('[data-model-icon="chatgpt"]').exists()).toBe(true);
    expect(desktop().get('[data-session-note="received"]').text()).toContain('来自');
    const icons = desktop()
      .findAll('aside [data-model-icon]')
      .map((icon) => icon.attributes('data-model-icon'));
    expect(icons).toEqual(expect.arrayContaining(['gemini', 'chatgpt', 'deepseek']));
    expect(preview.find('.handset').exists()).toBe(false);
    expect(desktop().get('.composer-surface').text()).toContain('Medium');
    await preview.setProps({ sceneActive: true });
    expect(desktop().text()).toContain(frontend.question);
    async function watchExchange(mobile: boolean) {
      const device = mobile ? phone : desktop;
      const feed = () => device().get('.feed');
      const sent = () => feed().find('[data-session-note="sent"]');
      const received = () => feed().find('[data-session-note="received"]');
      async function until(visible: () => boolean) {
        for (let i = 0; i < 100 && !visible(); i++) await vi.advanceTimersByTimeAsync(100);
        expect(visible()).toBe(true);
      }

      if (!mobile) await until(() => preview.find('.drag-label').exists());
      await until(() => sent().exists());
      expect(sent().text()).toContain(exchange[0]);
      if (!mobile) {
        const running = '[data-status-indicator="running"]';
        const spinner = desktop().get(`[data-tour="client"] ${running}`);
        expect(spinner.attributes('aria-label')).toBe('正在生成');
        expect(desktop().get('.hosts').find(running).exists()).toBe(false);
      }
      async function watchDrawer() {
        await until(() => preview.find('.pointer').exists());
        const start = Date.now();
        await until(() => phone().find('.device-menu').exists());
        await until(() => !phone().find('.drawer').exists());
        expect(Date.now() - start).toBe(3000);
      }
      if (mobile) await watchDrawer();
      await until(() => feed().text().includes(backend.question));
      expect(received().text()).toContain(exchange[0]);
      expect(received().get('.identity').text()).toContain('MacBook Pro');
      expect(received().find('[data-model-icon="gemini"]').exists()).toBe(true);
      expect(device().get('.composer-surface').text()).toContain('High');
      const opened = Date.now();
      await until(() => feed().text().includes(routeCheck));
      await until(() => feed().find('.requests').exists() && feed().get('.requests').text().includes('400'));
      expect(feed().text()).not.toContain('200');
      await until(() => feed().get('.requests').text().includes('200'));
      expect(sent().exists()).toBe(false);
      await until(() => sent().exists());
      expect(Date.now() - opened).toBe(2500);
      expect(sent().text()).toContain(exchange[1]);
      await vi.advanceTimersByTimeAsync(1400);
      expect(sent().text()).toContain(exchange[1]);
      expect(preview.find('.pointer').exists()).toBe(false);
      await vi.advanceTimersByTimeAsync(100);
      expect(preview.find('.pointer').exists()).toBe(true);
      if (mobile) await watchDrawer();
      await until(() => feed().text().includes(frontend.question));
      expect(received().text()).toContain(exchange[1]);
      expect(device().get('.composer-surface').text()).toContain('Medium');
      const returned = Date.now();
      await until(() => feed().text().includes(frontend.result));
      expect(Date.now() - returned).toBe(1500);
      if (!mobile) {
        await until(() => desktop().text().includes('new URLSearchParams'));
        await until(() => !desktop().find('.tools').exists());
      }
    }
    await watchExchange(false);
    expect(desktop().find('.sidebar-settings').exists()).toBe(true);
    await devices[1].trigger('click');
    expect(devices[1].attributes('aria-pressed')).toBe('true');
    expect(preview.find('.computer').exists()).toBe(false);
    expect(phone().find('.hosts').exists()).toBe(false);
    expect(phone().text()).not.toContain(exchange[1]);
    await watchExchange(true);
    await devices[0].trigger('click');
    expect(desktop().text()).not.toContain(exchange[1]);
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
      await vi.dynamicImportSettled();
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
  localStorage.setItem('curio.intro.language', 'en');
  const page = mount(IntroductionPage, { props: { portal: true } });
  try {
    await vi.dynamicImportSettled();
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

it('介绍页默认使用中文，在普通与体验模式下均独立渲染且对齐当前能力', async () => {
  localStorage.removeItem('curio.intro.language');
  const guide = 'https://github.com/H-Major/Curio#快速开始';
  const normal = mount(IntroductionPage);
  try {
    await vi.dynamicImportSettled();
    expect(normal.attributes('lang')).toBe('zh-CN');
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
    const menu = normal.get('#harnesses figure');
    const names = [
      'Codex',
      'OpenCode',
      'Antigravity',
      'DeepSeek Harness',
    ];
    for (const list of [normal.get('#harnesses .harness-list'), menu.get('ul')]) {
      expect(list.findAll('li').map((item) => item.text())).toEqual(names);
      expect(list.findAll('.harness-icon')).toHaveLength(4);
    }
    expect(menu.find('[aria-label="思考强度"]').exists()).toBe(true);
    expect(menu.text()).toContain('High');
    expect(normal.findAll('#faq details')).toHaveLength(7);
    expect(normal.findAll('main > section').map((section) => section.attributes('id'))).toEqual([
      undefined,
      'preview',
      'devices',
      'agents',
      'tools',
      'harnesses',
      'download',
      'models',
      'faq',
    ]);
    expect(normal.findAll('header nav a').map((link) => link.attributes('href'))).toEqual([
      '#overview',
      '#preview',
      '#harnesses',
      '#download',
      '#faq',
    ]);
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
    await vi.dynamicImportSettled();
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

it('手机保留三问和下方切换按钮，跨过断点后桌面预览前置且保留阅读状态', async () => {
  mobileViewport(390);
  const viewport = Object.assign(new EventTarget(), { matches: true });
  vi.stubGlobal('matchMedia', (query: string) =>
    query === '(width < 640px)' ? viewport : new EventTarget(),
  );
  const page = mount(IntroductionPage, { props: { portal: true } });
  try {
    await vi.dynamicImportSettled();
    const checkPhone = () => {
      expect(page.find('.intro-copy + .portal-actions').exists()).toBe(true);
      expect(page.findAll('.intro-questions li')).toHaveLength(3);
      expect(page.find('.intro-invitation').exists()).toBe(true);
      expect(page.find('#harnesses + #preview > h2').exists()).toBe(true);
      expect(page.find('#preview .stage + .device-switch').exists()).toBe(true);
      expect(page.find('#harnesses .mobile-options').exists()).toBe(true);
    };
    checkPhone();
    expect(page.find('#preview .handset').exists()).toBe(true);
    await page.get('#preview .device-switch button').trigger('click');
    await page.get('.language-switch').trigger('click');
    const faq = page.get<HTMLDetailsElement>('#faq details');
    faq.element.open = true;
    await faq.trigger('toggle');
    for (const mobile of [false, true]) {
      viewport.matches = mobile;
      viewport.dispatchEvent(new Event('change'));
      await vi.dynamicImportSettled();
      expect(page.attributes('lang')).toBe('en');
      expect(page.get<HTMLDetailsElement>('#faq details').element.open).toBe(true);
      expect(page.find('#preview .computer').exists()).toBe(true);
      if (mobile) checkPhone();
      else {
        expect(page.find('.title-group + .portal-actions + .intro-copy').exists()).toBe(true);
        expect(page.find('.intro-questions, #preview h2').exists()).toBe(false);
        expect(page.find('.hero + #preview + #devices').exists()).toBe(true);
        expect(page.find('#preview .device-switch + .stage').exists()).toBe(true);
        expect(page.find('#harnesses .menus').exists()).toBe(true);
      }
    }
  } finally {
    page.unmount();
    vi.unstubAllGlobals();
    localStorage.removeItem('curio.intro.language');
  }
});
