/// <reference types="vitest/jsdom" />
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import DemoWorkspace from '@/components/intro/DemoWorkspace.vue';
import FeatureShowcase from '@/components/intro/FeatureShowcase.vue';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import { checklistRequest, debounce, delay, search } from '@/components/intro/conversation';
import { experienceKey } from '@/lib/experience';
import { downloadRelease } from '@/lib/projectLinks';

it('从原文打开不同分支，双栏草稿和已发送的追问在切换设备时各自保留', async () => {
  const wrapper = mount(DemoWorkspace, { props: { mobile: false } });
  const parent = () => wrapper.get('[aria-label="上级对话面板"]');
  const current = () => wrapper.get('[aria-label="当前对话面板"]');
  const fill = '[aria-label="填入示例追问"]';
  try {
    expect(current().text()).toContain(debounce.turns[1].answer);
    await parent().get(fill).trigger('click');
    await parent()
      .findAll('button')
      .find((b) => b.text() === delay.quote)!
      .trigger('click');
    expect(current().get('blockquote').text()).toBe(delay.quote);
    expect(wrapper.get('header nav').text()).toBe(`${search.title}${delay.title}`);
    await current().get(fill).trigger('click');
    await wrapper.setProps({ mobile: true });
    expect(wrapper.get('header nav').text()).toBe(delay.title);
    expect(wrapper.find('[aria-label="上级对话面板"]').exists()).toBe(false);
    expect(current().text()).toContain(delay.turns[2].prompt);
    await current().get('[aria-label="发送示例问题"]').trigger('click');
    await wrapper.setProps({ mobile: false });
    expect(wrapper.get('header nav').text()).toBe(`${search.title}${delay.title}`);
    expect(current().text()).toContain(delay.turns[2].answer);
    expect(parent().text()).toContain(search.turns[1].prompt);
    expect(parent().text()).not.toContain(search.turns[1].answer);
  } finally {
    wrapper.unmount();
  }
});

it('介绍页独立展示设置，无需账号即可切换模型、调整提问选项和查看用量', async () => {
  const scroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  const wrapper = mount(DemoWorkspace, {
    attachTo: document.body,
    props: { mobile: false },
  });
  const body = new DOMWrapper(document.body);
  try {
    expect(wrapper.find('[data-testid="view-mode-toggle"]').exists()).toBe(true);
    const sidebar = wrapper.get('aside');
    await sidebar
      .findAll('button')
      .find((b) => b.text() === '新聊天')!
      .trigger('click');
    expect(sidebar.text()).not.toContain('给搜索框加防抖');
    await wrapper.get('[aria-label="发送示例问题"]').trigger('click');
    expect(sidebar.text()).toContain('给搜索框加防抖');
    expect(sidebar.text()).toContain('优化搜索框请求');
    await sidebar
      .findAll('button')
      .find((b) => b.text().trim() === '设置')!
      .trigger('click');
    expect(body.find('[data-testid="composer-options"]').exists()).toBe(false);
    const settings = wrapper.get('[aria-label="设置"]');
    await settings.findAll('nav button')[1].trigger('click');
    await settings
      .findAll('button[aria-pressed]')
      .find((button) => button.text().startsWith('详尽'))!
      .trigger('click');
    expect(settings.text()).toContain('工具权限');
    expect(settings.text()).toContain('自动审批（默认）');
    await settings.findAll('nav button')[3].trigger('click');
    expect(settings.text()).toContain('Antigravity');
    expect(settings.text()).toContain('DeepSeek Harness');
    await settings.get('button').trigger('click');
    await wrapper.setProps({ mobile: true });
    expect(wrapper.find('[data-testid="view-mode-toggle"]').exists()).toBe(false);
    const tools = wrapper.get('[data-testid="composer-toggle"]');
    async function usage() {
      await tools.trigger('click');
      await flushPromises();
      const text = body.get('[data-testid="composer-tools"]').text();
      await tools.trigger('click');
      return text;
    }
    const initial = await usage();
    expect(initial).toContain('1.05M');
    expect(initial.match(/\d+%/g)).toEqual([
      expect.stringMatching(/^(8\d|90)%$/),
      expect.stringMatching(/^(8\d|90)%$/),
    ]);
    expect(await usage()).toBe(initial);
    const trigger = wrapper.get('[data-testid="composer-harness"]');
    await trigger.trigger('click');
    await flushPromises();
    const menu = body.get('[data-testid="composer-options"]');
    expect(menu.find('[aria-label="回答篇幅"]').exists()).toBe(false);
    async function choose(field: 'harness' | 'model', labels: string[]) {
      await menu.get(`[data-field="${field}"]`).trigger('click');
      const options = menu.findAll('button[aria-pressed]');
      expect(options.map((option) => option.text())).toEqual(labels);
      await options[1].trigger('click');
      expect(menu.get(`[data-field="${field}"]`).text()).toContain(labels[1]);
    }
    const slider = () => menu.get('input[type="range"]');
    expect(slider().attributes('max')).toBe('6');
    await slider().setValue('6');
    expect(slider().attributes('aria-valuetext')).toBe('Persistent');
    await choose('model', ['GPT-6.3 Astra', 'GPT-6.2 Sol']);
    expect(slider().attributes('aria-valuetext')).toBe('Medium');
    expect(slider().attributes('max')).toBe('5');
    await slider().setValue('5');
    expect(slider().attributes('aria-valuetext')).toBe('Ultra');
    await choose('harness', ['Codex', 'OpenCode']);
    expect(slider().attributes('max')).toBe('3');
    expect(trigger.find('[data-model-icon="deepseek"]').exists()).toBe(true);
    await choose('model', ['DeepSeek V4.1 Flash', 'Claude Opus 5.5']);
    expect(trigger.find('[data-model-icon="claude"]').exists()).toBe(true);
    expect(slider().attributes('max')).toBe('5');
    await slider().setValue('4');
    expect(slider().attributes('aria-valuetext')).toBe('XHigh');
    expect(trigger.text()).toBe('XHigh');
    await trigger.trigger('click');
    await tools.trigger('click');
    const toolsMenu = body.get('[data-testid="composer-tools"]');
    expect(toolsMenu.text()).toMatch(/上下文.*额度余量.*默认.*添加文件/s);
    expect(toolsMenu.get('[data-testid="verbosity-option-detailed"]').attributes('aria-pressed')).toBe(
      'true',
    );
    const concise = toolsMenu.get('[data-testid="verbosity-option-concise"]');
    await concise.trigger('click');
    expect(concise.attributes('aria-pressed')).toBe('true');
    await tools.trigger('click');
    expect(await usage()).toContain('1M');
  } finally {
    wrapper.unmount();
    HTMLElement.prototype.scrollIntoView = scroll;
  }
});

it('支持平铺与树形切换、桌面加号菜单、切换 Harness 分隔线、语音输入与开发项目右侧栏', async () => {
  const scroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  const wrapper = mount(DemoWorkspace, {
    attachTo: document.body,
    props: { mobile: false },
  });
  const body = new DOMWrapper(document.body);
  try {
    // 默认平铺，点击顶栏「树形排列」切为树形展示折叠箭头
    const modeSwitch = wrapper.get('button[aria-label="树形排列"]');
    expect(modeSwitch.attributes('aria-checked')).toBe('false');
    await modeSwitch.trigger('click');
    expect(modeSwitch.attributes('aria-checked')).toBe('true');
    expect(wrapper.find('button[aria-label="折叠下级分支"]').exists()).toBe(true);

    // 桌面端当前面板「＋」菜单显示回答篇幅、文件与用量
    const currentPane = () => wrapper.get('[aria-label="当前对话面板"]');
    await currentPane().get('[data-testid="composer-toggle"]').trigger('click');
    await flushPromises();
    const toolsMenu = body.get('[data-testid="composer-tools"]');
    expect(toolsMenu.find('[data-field]').exists()).toBe(false);
    expect(toolsMenu.find('input[type="range"]').exists()).toBe(false);
    expect(toolsMenu.findAll('svg[role="progressbar"]')).toHaveLength(2);
    await currentPane().get('[data-testid="composer-toggle"]').trigger('click');

    // 通过提问选项展开 Harness 列表并切换至 OpenCode
    await currentPane().get('[data-testid="composer-harness"]').trigger('click');
    await flushPromises();
    const optionsMenu = body.get('[data-testid="composer-options"]');
    await optionsMenu.get('[data-field="harness"]').trigger('click');
    expect(optionsMenu.find('[data-field="model"]').exists()).toBe(true);
    await optionsMenu.get('[data-testid="harness-option-opencode"]').trigger('click');
    await currentPane().get('[data-testid="composer-harness"]').trigger('click');
    expect(currentPane().text()).toContain('发送时将自动新建分支并切换至 OpenCode');

    // 点击麦克风模拟本地语音输入并完成后填入示例问题
    await currentPane().get('button[aria-label="体验语音输入"]').trigger('click');
    expect(currentPane().find('button[aria-label="取消录音"]').exists()).toBe(true);
    await currentPane().get('button[aria-label="完成语音输入"]').trigger('click');
    expect(currentPane().text()).toContain(debounce.turns[2].prompt);

    // 发送后展示切换 Harness 分隔线并保留先前对话
    await currentPane().get('button[aria-label="发送示例问题"]').trigger('click');
    const divider = currentPane().get('[role="separator"]');
    expect(divider.text()).toContain('已从 Codex 切换至 OpenCode');
    expect(currentPane().text()).toContain(debounce.turns[0].prompt);

    // 普通项目打开右侧栏显示「资料」及回答生成的文件
    await wrapper.get('[data-testid="demo-right-sidebar-toggle"]').trigger('click');
    expect(wrapper.get('[aria-label="会话右侧栏"]').text()).toContain('debounce.ts');

    // 切换到开发项目 search-ui，点击工作目录打开右侧「文件系统」及 Git/终端选项卡
    await wrapper
      .get('aside')
      .findAll('button')
      .find((b) => b.text().includes('search-ui'))!
      .trigger('click');
    await wrapper
      .get('aside')
      .findAll('button')
      .find((b) => b.text().includes('修复搜索框单测'))!
      .trigger('click');
    const directory = wrapper.get('button[title="打开开发工具"]');
    expect(directory.text()).toBe('search-ui·search-ui');
    const rightSidebar = wrapper.get('[aria-label="会话右侧栏"]');
    expect(rightSidebar.text()).toContain('feat/search-debounce');
    await directory.trigger('click');
    expect(rightSidebar.text()).toContain('src/search.ts');

    // 文件系统预览支持编辑、未保存指示与本地保存，并可切换文件
    const editor = rightSidebar.get('textarea[aria-label="编辑 src/search.ts"]');
    await editor.setValue((editor.element as HTMLTextAreaElement).value + '\n// demo');
    expect(rightSidebar.find('[aria-label="有未保存编辑"]').exists()).toBe(true);
    expect(rightSidebar.find('[aria-label="查看源码"]').exists()).toBe(false);
    await rightSidebar.get('button[aria-label="保存"]').trigger('click');
    expect(rightSidebar.find('[aria-label="有未保存编辑"]').exists()).toBe(false);
    expect(rightSidebar.text()).toContain('已保存（预览）');
    await rightSidebar.findAll('button').find((b) => b.text().trim() === 'README.md')!.trigger('click');
    await vi.dynamicImportSettled();
    await rightSidebar.get('input[type=checkbox]').setValue(false);
    expect(rightSidebar.find('[aria-label="有未保存编辑"]').exists()).toBe(true);
    await rightSidebar.get('button[aria-label="保存"]').trigger('click');
    expect(rightSidebar.find('[aria-label="有未保存编辑"]').exists()).toBe(false);

    // 终端预览支持运行模拟命令、快捷按键与后台命令
    await rightSidebar.findAll('[role="tab"]').find((t) => t.text().includes('终端'))!.trigger('click');
    await rightSidebar.get('input[aria-label="输入示例终端命令"]').setValue('git status');
    await rightSidebar.findAll('button').find((b) => b.text().trim() === '运行')!.trigger('click');
    expect(rightSidebar.text()).toContain('On branch feat/search-debounce');
    await rightSidebar.findAll('button').find((b) => b.text().trim() === 'Ctrl+C')!.trigger('click');
    expect(rightSidebar.text()).toContain('^C');
    await rightSidebar.get('input[aria-label="后台命令"]').setValue('pnpm build');
    await rightSidebar.findAll('button').find((b) => b.text().trim() === '后台运行')!.trigger('click');
    expect(rightSidebar.get('select[aria-label="当前示例终端"]').text()).toContain('pnpm build');

    // 移动端设置先展示分类菜单，点选进入详情并可返回设置菜单
    await wrapper.setProps({ mobile: true });
    await wrapper.get('[data-sidebar-trigger]').trigger('click');
    await wrapper.get('aside').findAll('button').find((b) => b.text().trim() === '设置')!.trigger('click');
    const mobileSettings = wrapper.get('[aria-label="设置"]');
    expect(mobileSettings.find('nav[aria-label="设置分类"]').exists()).toBe(true);
    expect(mobileSettings.find('h2').exists()).toBe(false);
    await mobileSettings.findAll('nav button').find((b) => b.text().includes('输入与语音'))!.trigger('click');
    expect(mobileSettings.get('h2').text()).toBe('输入与语音');
    await mobileSettings.get('button[role="switch"]').trigger('click');
    await mobileSettings.findAll('button').find((b) => b.text().includes('返回对话'))!.trigger('click');
    expect(wrapper.find('button[aria-label="体验语音输入"]').exists()).toBe(false);
  } finally {
    wrapper.unmount();
    HTMLElement.prototype.scrollIntoView = scroll;
  }
});

it('预览自动播放时锁住工作区，关闭动画后双端共用手动进度', async () => {
  vi.useFakeTimers();
  const wrapper = mount(WorkspacePreview, { props: { sceneActive: false } });
  const current = () => wrapper.get('[aria-label="当前对话面板"]');
  const locked = () => !!current().element.closest('[inert]');
  try {
    expect(locked()).toBe(false);
    await wrapper.setProps({ sceneActive: true });
    expect(locked()).toBe(true);
    expect(current().text()).toContain(search.turns[0].prompt);
    expect(wrapper.find('[aria-label="上级对话面板"]').exists()).toBe(false);
    expect(wrapper.get('aside').text()).not.toContain(debounce.title);
    // Advance to the actual selection and first send without pinning the animation duration.
    let sawSelection = false;
    for (let i = 0; i < 60 && !current().text().includes(debounce.turns[0].prompt); i++) {
      await vi.advanceTimersByTimeAsync(250);
      sawSelection ||= current().text().includes('新建分支');
    }
    expect(sawSelection).toBe(true);
    expect(wrapper.get('[aria-label="上级对话面板"]').text()).toContain(search.turns[0].answer);
    expect(current().get('blockquote').text()).toBe(debounce.quote);
    expect(current().text()).toContain(debounce.turns[0].prompt);
    await wrapper.get('button[aria-label="关闭动画"]').trigger('click');
    expect(locked()).toBe(false);
    await current().get('[aria-label="填入示例追问"]').trigger('click');
    const draft = current().text();
    expect(draft).toContain(debounce.turns[2].prompt);

    await wrapper.get('button[aria-label="开启动画"]').trigger('click');
    await wrapper.get('[aria-label="预览设备"] button:last-child').trigger('click');
    expect(locked()).toBe(true);
    expect(current().text()).toContain(search.turns[0].prompt);
    expect(current().text()).not.toContain(debounce.turns[2].prompt);
    await wrapper.get('button[aria-label="关闭动画"]').trigger('click');
    expect(locked()).toBe(false);
    expect(current().text()).toContain(debounce.turns[2].prompt);
  } finally {
    wrapper.unmount();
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
    expect(page.findAll('address p').map((line) => line.text())).toEqual([affiliation, affiliation]);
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
    const targets = links.map(link => link.attributes('href'));
    await toggle.trigger('click');
    expect(page.attributes('lang')).toBe('zh-CN');
    expect(page.get('#download .subtitle').text()).toContain('正式版');
    expect(page.findAll('#download a').map(link => link.attributes('href'))).toEqual(targets);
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
    expect(menu.findAll('li').map((item) => item.text())).toEqual([
      'Codex',
      'OpenCode',
      'Antigravity',
      'DeepSeek Harness',
    ]);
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
      'feature-branches',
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
    expect(normal.get('#feature-branches').text()).toContain('分支全景图');
    expect(normal.get('#feature-tabs').text()).toContain('平铺列表');
    expect(normal.get('#feature-tabs').text()).toContain('树形排列');
    expect(normal.text()).toContain('文件系统 / 文本编辑器');
    expect(normal.text()).toContain('交互终端');
    expect(normal.text()).toContain('本地语音输入');
    expect(normal.text()).toContain('怎么开分支或中途切换 Harness？');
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

    // 重点能力区的预览入口可直接跳转到对应面板或触发语音模拟
    await normal.get('#feature-directory a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.get('[aria-label="会话右侧栏"]').text()).toContain('feat/search-debounce');
    expect(normal.text()).toContain('~/projects/search-ui');

    await normal.get('#feature-editor a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.get('[aria-label="会话右侧栏"]').text()).toContain('src/search.ts');

    await normal.get('#feature-terminal a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.get('[aria-label="会话右侧栏"]').text()).toContain('pnpm test search');

    await normal.get('#feature-guidance a[href="#preview"]').trigger('click');
    await flushPromises();
    const queueBlock = normal.get('[data-demo-queue]');
    expect(queueBlock.text()).toContain('排队中');
    await queueBlock.findAll('button').find((b) => b.text().includes('引导'))!.trigger('click');
    await flushPromises();
    expect(normal.find('[data-guidance-slot]').exists()).toBe(true);
    expect(normal.get('[aria-label="当前对话面板"]').text()).toContain('收到，已跳过组件改动');

    // 点击回答下方的改动文件标签可在右侧文件系统打开对应文件
    await normal.get('[aria-label="当前对话面板"] button[title="在右侧栏打开 tests/search.test.ts"]').trigger('click');
    await flushPromises();
    expect(normal.get('[aria-label="会话右侧栏"]').text()).toContain('tests/search.test.ts');

    await normal.get('#feature-git a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.get('[aria-label="会话右侧栏"]').text()).toContain('当前工作树');

    await normal.get('#feature-materials a[href="#preview"]').trigger('click');
    await flushPromises();
    const materials = normal.get('[aria-label="会话右侧栏"]');
    for (const file of [...checklistRequest.attachments, ...checklistRequest.files]) {
      expect(materials.text()).toContain(file.name);
    }

    await normal.get('#feature-voice a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.find('button[aria-label="取消录音"]').exists()).toBe(true);

    await normal.get('#feature-panorama a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.find('[aria-label="对话全景图"]').exists()).toBe(true);

    await normal.get('#feature-tabs a[href="#preview"]').trigger('click');
    await flushPromises();
    expect(normal.find('button[aria-label="树形排列"]').attributes('aria-checked')).toBe('true');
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
    // Native clicks still reach Vue listeners when the wall clock is adjusted.
    demo.get<HTMLButtonElement>('button[aria-label="关闭动画"]').element.click();
    await flushPromises();
    demo.get<HTMLButtonElement>('button[aria-label="新建项目"]').element.click();
    await flushPromises();
    expect(demo.get('.masthead .action[href="#download"]').text()).toBe('下载');
    expect(demo.findAll('.masthead button').map((button) => button.text())).toEqual(['EN']);
    expect(demo.get('footer a[href="#download"]').text()).toBe('下载体验Curio');
    const start = demo.get<HTMLButtonElement>('.hero button');
    expect(start.text()).toBe('立即体验Curio');
    for (const area of ['[role="dialog"]', 'footer']) {
      const link = demo.get(`${area} a[href="${guide}"]`);
      expect(link.attributes('rel')).toContain('noreferrer');
    }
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
