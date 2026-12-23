import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import DemoWorkspace from '@/components/intro/DemoWorkspace.vue';
import { debounce, delay, search } from '@/components/intro/conversation';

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
    await current().get(fill).trigger('click');
    await wrapper.setProps({ mobile: true });
    expect(wrapper.find('[aria-label="上级对话面板"]').exists()).toBe(false);
    expect(current().text()).toContain(delay.turns[2].prompt);
    await current().get('[aria-label="发送示例问题"]').trigger('click');
    await wrapper.setProps({ mobile: false });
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
    await wrapper.get('[aria-label^="账号菜单"]').trigger('click');
    await wrapper.get('[role="menuitem"]').trigger('click');
    expect(body.find('[data-testid="composer-options"]').exists()).toBe(false);
    const settings = wrapper.get('[aria-label="设置"]');
    await settings.findAll('nav button')[1].trigger('click');
    await settings.findAll('button[aria-pressed]')[2].trigger('click');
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
    expect(menu.get('[data-testid="verbosity-option-detailed"]').attributes('aria-pressed')).toBe(
      'true',
    );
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
    expect(slider().attributes('aria-valuetext')).toContain('persistent');
    await choose('model', ['GPT-6.3 Astra', 'GPT-6.2 Sol']);
    expect(slider().attributes('aria-valuetext')).toContain('medium');
    expect(slider().attributes('max')).toBe('5');
    await slider().setValue('5');
    expect(slider().attributes('aria-valuetext')).toContain('ultra');
    await choose('harness', ['Codex', 'OpenCode']);
    expect(slider().attributes('max')).toBe('3');
    await choose('model', ['DeepSeek V4.1 Flash', 'Claude Opus 5.5']);
    expect(slider().attributes('max')).toBe('5');
    await slider().setValue('4');
    expect(slider().attributes('aria-valuetext')).toContain('xhigh');
    const concise = menu.get('[data-testid="verbosity-option-concise"]');
    await concise.trigger('click');
    expect(concise.attributes('aria-pressed')).toBe('true');
    await trigger.trigger('click');
    expect(await usage()).toContain('1M');
  } finally {
    wrapper.unmount();
    HTMLElement.prototype.scrollIntoView = scroll;
  }
});
