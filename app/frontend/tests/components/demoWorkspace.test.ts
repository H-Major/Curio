/// <reference types="vitest/jsdom" />
import { mobileViewport } from '../mobileViewport';
import { flushPromises, mount } from '@vue/test-utils';
import { nextTick } from 'vue';
import { initialScene, type Scene } from '@/components/intro/previewTour';
import AgentShowcase from '@/components/intro/AgentShowcase.vue';
import { agentConversation } from '@/demo/fixtures';
import { mountDemo } from '@/demo/mount';
import type { DemoFrame, DemoState } from '@/demo/frame';
import { expect, it, vi } from 'vitest';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import { frontend, backend, exchange, routeCheck } from '@/components/intro/conversation';
import { experienceKey } from '@/lib/experience';
import { downloadRelease } from '@/lib/projectLinks';

it('工作区演示切换设备后等新画框就绪再播放，离开后可重播', async () => {
  vi.useFakeTimers();
  const preview = mount(WorkspacePreview, { props: { sceneActive: false } });
  const devices = preview.findAll('.device-switch button');
  let snapshot: DemoState;
  async function ready() {
    const frame = preview.get('iframe');
    expect(frame.attributes('inert')).toBeDefined();
    (frame.element as DemoFrame).renderDemo = (state) => {
      snapshot = state;
    };
    await frame.trigger('demo-ready');
    await vi.advanceTimersByTimeAsync(20);
  }
  async function until(check: (scene: DemoState['scene']) => boolean) {
    for (let i = 0; i < 100 && !check(snapshot.scene); i++) await vi.advanceTimersByTimeAsync(100);
    expect(check(snapshot.scene)).toBe(true);
  }
  try {
    await ready();
    expect(snapshot!.scene.result).toBe(frontend.result);
    await preview.setProps({ sceneActive: true });
    await until((s) => s.dragging);
    await until((s) => s.reference && !!s.draft);
    await until((s) => s.sent);
    await until((s) => s.linux);
    expect(snapshot!.scene.check).toBe(routeCheck);
    await vi.advanceTimersByTimeAsync(2000);
    expect(snapshot!.scene.requestCount).toBe(2);
    expect(snapshot!.scene.replied).toBe(false);
    await vi.advanceTimersByTimeAsync(500);
    expect(snapshot!.scene.replied).toBe(true);
    await until((s) => !s.linux);
    await vi.advanceTimersByTimeAsync(1500);
    expect(snapshot!.scene.result).toBe(frontend.result);
    await until((s) => s.testFile);
    await until((s) => !s.files);
    await devices[1].trigger('click');
    expect(devices[1].attributes('aria-pressed')).toBe('true');
    await ready();
    expect(snapshot!.mobile).toBe(true);
    for (const toBackend of [true, false]) {
      await until((s) => s.drawer);
      await until((s) => s.menu);
      await until((s) => s.closingDrawer);
      expect(snapshot!.scene.linux).toBe(toBackend);
      await until((s) => !s.drawer);
    }
    await devices[0].trigger('click');
    await ready();
    expect(snapshot!.scene.sent).toBe(false);
    await preview.setProps({ sceneActive: false });
    expect(snapshot!.scene.done).toBe(true);
    await preview.setProps({ sceneActive: true });
    expect(snapshot!.scene.done).toBe(false);
  } finally {
    preview.unmount();
    vi.useRealTimers();
  }
});

it('跨设备协作只拖入一次，四个会话沿已有引用发问并逐一回信', async () => {
  vi.useFakeTimers();
  const preview = mount(AgentShowcase, { props: { playing: true } });
  const visits: Scene[] = [];
  let drags = 0;
  try {
    const frame = preview.get('iframe');
    (frame.element as DemoFrame).renderDemo = ({ scene }) => {
      const last = visits.at(-1);
      if (scene.dragging && !last?.dragging) drags++;
      if (last?.agent === scene.agent) visits.pop();
      visits.push(scene);
    };
    await frame.trigger('demo-ready');
    await vi.runAllTimersAsync();

    expect(drags).toBe(1);
    const chats = visits.map((scene) => agentConversation(scene, (text) => text));
    expect(chats.map((chat) => chat.id)).toEqual([
      'client',
      'source',
      'advisor',
      'artist',
      'advisor',
      'source',
      'client',
    ]);
    for (const [i, chat] of chats.slice(0, -1).entries()) {
      const next = chats[i + 1];
      const sent = chat.turns.at(-1)?.answer_versions[0].sent_messages?.[0];
      const received = next.turns.at(-1)?.question_files?.session_message;
      expect(sent).toMatchObject({ direction: 'sent', name: next.title });
      expect(received).toMatchObject({
        direction: 'received',
        name: chat.title,
        content: sent?.content,
      });
      if (i < 3) {
        const shared = chat.turns.find(
          (t) => t.question_files?.session_message?.direction === 'shared',
        );
        expect(shared?.question_files?.session_message?.references).toEqual([next.title]);
      }
    }
    expect(visits.at(-1)?.done).toBe(true);
    expect(chats.at(-1)?.turns.at(-1)?.answer_versions[0].raw_text).toBeTruthy();
  } finally {
    preview.unmount();
    vi.useRealTimers();
  }
});

it('隔离工作区用真实侧栏、消息和输入框呈现合成会话，未调用网络或保存用户偏好', async () => {
  const frame = document.createElement('iframe') as DemoFrame;
  document.body.append(frame);
  const fetch = vi.fn();
  vi.stubGlobal('fetch', fetch);
  const write = vi.spyOn(Storage.prototype, 'setItem');
  const html = document.documentElement;
  const original = [html.className, html.lang];
  try {
    await mountDemo(frame);
    const scene = {
      ...initialScene(),
      asked: true,
      sent: true,
      replied: true,
      result: frontend.result,
    };
    frame.renderDemo!({ scene });
    await nextTick();
    const root = document.getElementById('root')!;
    const selected = () => root.querySelector('[role="tab"][aria-selected="true"]');
    expect(selected()?.textContent).toContain('全部设备');
    expect(root.querySelectorAll('[data-testid="branch-pane-single"]')).toHaveLength(1);
    expect(root.querySelector('.sidebar-row[data-branch-id="source"]')?.textContent).toContain(
      backend.title,
    );
    expect(root.querySelector('[data-session-note="shared"]')?.textContent).toContain(
      frontend.followUp,
    );
    expect(root.querySelector('[data-session-note="received"]')?.textContent).toContain(
      exchange[1],
    );
    expect(root.querySelector('[data-testid="composer-harness"]')?.textContent).toContain('Medium');
    frame.renderDemo!({ scene: { ...scene, linux: true } });
    await nextTick();
    expect(root.querySelector('[data-session-note="received"]')?.textContent).toContain(
      exchange[0],
    );
    expect(root.querySelector('[data-testid="composer-harness"]')?.textContent).toContain('High');
    frame.renderDemo!({ scene, host: 'Linux' });
    await nextTick();
    expect(selected()?.textContent).toContain('Linux');
    frame.renderDemo!({ scene, localOnly: true });
    await nextTick();
    expect(root.querySelector('[role="tablist"]')).toBeNull();
    expect(root.querySelector('.sidebar-row[data-branch-id="source"]')).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
    expect(write).not.toHaveBeenCalled();
  } finally {
    frame.disposeDemo?.();
    frame.remove();
    document.getElementById('root')?.remove();
    [html.className, html.lang] = original;
    write.mockRestore();
    vi.unstubAllGlobals();
  }
});

it('首次使用演示在同一桌面窗口完成导入，从侧栏打开已选会话的历史问答', async () => {
  const frame = document.createElement('iframe') as DemoFrame;
  document.body.append(frame);
  const scene = initialScene();
  const html = document.documentElement;
  const original = [html.className, html.lang];
  const chrome = html.dataset.curioChrome;
  const fetch = vi.fn();
  vi.stubGlobal('fetch', fetch);
  async function render(firstUse: NonNullable<DemoState['firstUse']>) {
    frame.renderDemo!({ scene, localOnly: true, firstUse });
    await nextTick();
  }
  try {
    await mountDemo(frame);
    await render({ page: 'connections', download: 0 });
    const root = document.getElementById('root')!;
    const desktop = root.querySelector('.machine-shell');
    expect(desktop).not.toBeNull();
    expect(html.dataset.curioChrome).toBe('macos');
    expect(root.querySelector('[data-first-install]')).not.toBeNull();
    await render({ page: 'connections', download: 52 });
    expect(root.querySelector('progress')?.value).toBe(0.52);
    await render({ page: 'connections', download: 'installed' });
    expect(root.querySelector('[data-first-install], progress')).toBeNull();
    expect(root.querySelector('[data-first-projects]')).not.toBeNull();
    await render({ page: 'projects', download: 'installed' });
    expect(root.querySelector('.machine-shell')).toBe(desktop);
    root.querySelector<HTMLButtonElement>('.session-button')!.click();
    await vi.dynamicImportSettled();
    await flushPromises();
    const names = [...document.querySelectorAll('.session-list .name')].map((row) =>
      row.textContent!.trim(),
    );
    expect(names.length).toBeGreaterThan(1);
    await render({ page: 'sidebar', download: 'installed' });
    expect(root.querySelector('.machine-shell')).toBe(desktop);
    expect(root.querySelector('[data-testid="home-workspace"]')).not.toBeNull();
    const chats = root.querySelectorAll<HTMLElement>(
      '[data-testid="desktop-sidebar"] [data-branch-id]',
    );
    expect(chats).toHaveLength(names.length);
    names.forEach((name, i) => expect(chats[i].textContent).toContain(name));
    chats[0].click();
    await flushPromises();
    expect(root.querySelector('.machine-shell')).toBe(desktop);
    expect(chats[0].querySelector('[aria-current="page"]')?.isConnected).toBe(true);
    expect(root.querySelector('.workspace-header')?.textContent).toContain(names[0]);
    const pane = root.querySelector<HTMLElement>('[data-testid="branch-pane-single"]')!;
    expect(pane.dataset.branchId).toBe(chats[0].dataset.branchId);
    expect(pane.querySelectorAll('[data-testid="question-bubble"]')).toHaveLength(2);
    const answers = pane.querySelectorAll('[data-answer-card] .curio-prose');
    expect(answers).toHaveLength(2);
    answers.forEach((answer) => expect(answer.textContent?.trim()).toBeTruthy());
    await render({ page: 'scan', download: 0 });
    await render({ page: 'sidebar', download: 'installed' });
    expect(root.querySelector('[data-testid="home-workspace"]')).not.toBeNull();
    expect(root.querySelector('[data-message-content]')).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  } finally {
    frame.disposeDemo?.();
    frame.remove();
    document.getElementById('root')?.remove();
    [html.className, html.lang] = original;
    if (chrome === undefined) delete html.dataset.curioChrome;
    else html.dataset.curioChrome = chrome;
    vi.unstubAllGlobals();
  }
});

it.each([
  ['https://chat.curio.net.cn/', 'https://link.curio.net.cn/connect'],
  ['http://chat.curio.net.cn:8080/', 'https://link.curio.net.cn/connect'],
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

it('中转站页眉和十一个下载入口共用服务端确认的正式版，切换语言保留链接和展开状态', async () => {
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
    expect(links).toHaveLength(11);
    const intel = page.get('#download tbody tr:last-child td:first-of-type');
    expect(intel.text()).toBe('Intel-based Macs are unsupported');
    expect(intel.find('a, button').exists()).toBe(false);
    expect(
      links.filter((link) => link.find('.download-recommendation').exists())
        .map((link) => link.attributes('href')),
    ).toEqual([expect.stringMatching(/windows-x64-setup\.exe$/)]);
    const arm = page.findAll('#download tbody tr:nth-child(-n+2) td:last-child a');
    expect(arm.map((link) => link.attributes('href')?.split('Curio-8.1.10-')[1])).toEqual([
      'windows-arm64-setup.exe', 'windows-arm64-portable.zip',
      'linux-aarch64.AppImage', 'linux-arm64.deb', 'linux-arm64.tar.gz',
    ]);
    for (const link of links) {
      expect(link.attributes('href')).toContain('/releases/download/v8.1.10/Curio-8.1.10-');
    }
    const faq = page.get('details').element as HTMLDetailsElement;
    faq.open = true;
    const toggle = page.get('header button');
    const targets = links.map((link) => link.attributes('href'));
    await toggle.trigger('click');
    expect(page.attributes('lang')).toBe('zh-CN');
    expect(intel.text()).toBe('不支持 Intel 芯片的 Mac');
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
    const platforms = download.findAll('tbody tr');
    expect(platforms.map((row) => row.get('th').text())).toEqual(['Windows', 'Linux', 'macOS']);
    expect(download.findAll('thead th').slice(1).map((cell) => cell.text())).toEqual(['x86_64', 'ARM64']);
    const { version, prerelease } = downloadRelease;
    const hasArm = version.localeCompare('0.5.13', 'en', { numeric: true }) > 0;
    expect(platforms.map((row) => row.findAll('button:disabled').length)).toEqual(
      hasArm ? [0, 0, 0] : [2, 3, 0],
    );
    expect(download.find('button[href]').exists()).toBe(false);
    expect(platforms[0].get('a').text()).toMatch(/\.exe.*推荐/);
    expect(platforms[2].get('td:last-child a').text()).toBe('.dmg');
    expect(download.text()).toContain(`v${version}`);
    expect(download.get('.subtitle span').text()).toBe(prerelease ? '预发布' : '正式版');
    const base = `https://github.com/H-Major/Curio/releases/download/v${version}/Curio-${version}`;
    expect(download.findAll('a').map((link) => link.attributes('href'))).toEqual([
      `${base}-windows-x64-setup.exe`,
      `${base}-windows-x64-portable.zip`,
      ...(hasArm ? [`${base}-windows-arm64-setup.exe`, `${base}-windows-arm64-portable.zip`] : []),
      `${base}-linux-x86_64.AppImage`,
      `${base}-linux-amd64.deb`,
      `${base}-linux-x86_64.tar.gz`,
      ...(hasArm ? [`${base}-linux-aarch64.AppImage`, `${base}-linux-arm64.deb`, `${base}-linux-arm64.tar.gz`] : []),
      `${base}-macos-arm64.dmg`,
    ]);
    expect(download.text()).toMatch(/Windows.*更多信息.*仍要运行/);
    expect(download.text()).toMatch(/macOS.*DMG.*应用程序/);
    expect(normal.get(`footer a[href="${guide}"]`).attributes('target')).toBe('_blank');
    for (const area of ['.hero', 'footer']) {
      expect(normal.get(area + ' a[href="#download"]').text()).toBe('下载体验Curio');
      expect(normal.get(area + ' address a').attributes('href')).toBe('https://github.com/H-Major');
    }
    const names = ['Codex', 'OpenCode', 'Antigravity', 'DeepSeek Harness'];
    const list = normal.get('#harnesses .harness-list');
    expect(list.findAll('li').map((item) => item.text())).toEqual(names);
    expect(list.findAll('.harness-icon')).toHaveLength(4);
    const onboarding = normal.get('#harnesses .subtitle + figure[data-scene="first-use"]');
    expect(onboarding.get('iframe').attributes('inert')).toBeDefined();
    expect(onboarding.text()).toBe('');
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
    expect(demo.find('#harnesses figure').exists()).toBe(false);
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
      expect(page.find('#harnesses .computer iframe').exists()).toBe(true);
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
        expect(page.find('#harnesses .computer iframe').exists()).toBe(true);
      }
    }
  } finally {
    page.unmount();
    vi.unstubAllGlobals();
    localStorage.removeItem('curio.intro.language');
  }
});
