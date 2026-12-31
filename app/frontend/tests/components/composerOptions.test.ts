import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ComposerOptions from '@/components/workspace/ComposerOptions.vue';
import { useModelChoices } from '@/composables/useModelChoices';
import ComposerEffort from '@/components/workspace/ComposerEffort.vue';
import ModelPages from '@/components/workspace/ModelPages.vue';
import { useSettingsStore } from '@/stores/settings';
import { workspaceFixture } from '../workspaceFixture';

describe('ComposerOptions', () => {
  workspaceFixture();

  it('等价订阅只显示一行，展开保留来源和原选择，隐藏其中一项不影响另一项', () => {
    const rows = useModelChoices();
    const [base] = useSettingsStore().modelsFor('codex');
    const native = { ...base, id: 'local', native: true, equivalent_model: 'saved' };
    const saved = { ...base, id: 'saved', native: false, equivalent_model: 'local' };
    const key = { ...base, id: 'key' };
    expect(rows([saved, native, key], null).map(m => m.id)).toEqual(['sources-local', 'key']);
    const [header] = rows([native, saved], 'saved');
    expect(header.connection_label).toBe('Curio 登录');
    header.toggle!();
    expect(rows([native, saved], 'saved').slice(1).map(m => m.id)).toEqual(['local', 'saved']);
    expect(rows([saved], 'saved')).toEqual([saved]);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('仅按有可见模型的连接分组，保留模型限定词、确认状态和同名模型的选择值', async () => {
    const settings = useSettingsStore();
    const harness = settings.registered.get('codex')!;
    const primary = {
      ...harness.models[0],
      connection_id: 'a',
      connection_label: '个人',
      label: '星云（预览）',
    };
    harness.models = [
      { ...primary, id: 'one', label: '星云（预览）（个人）' },
      {
        ...primary,
        id: 'two',
        connection_id: 'b',
        connection_label: '工作',
        source: 'go',
        label: '星云（预览）（Go）',
      },
      { ...primary, id: 'three', label: '月亮 · 个人', catalog_status: 'unconfirmed' },
    ];
    const preferences = settings.accountSettings!.harness_preferences.codex;
    preferences.hidden_models = ['two'];
    const wrapper = mount(ComposerOptions, {
      attachTo: document.body,
      props: {
        harnessId: 'codex',
        canChangeHarness: true,
        model: 'one',
        effort: null,
        disabled: false,
        saving: false,
      },
    });
    try {
      wrapper.vm.openPicker('model');
      await flushPromises();
      const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
      const list = menu.get('[aria-label="模型"]');
      expect(list.text()).not.toMatch(/个人|工作/);
      expect(list.findAll('[aria-pressed]').map((item) => item.text())).toEqual([
        '星云（预览）',
        '月亮（未确认）',
      ]);

      preferences.hidden_models = [];
      await flushPromises();
      const groups = list.findAll('[role="group"]');
      expect(groups.map((group) => group.attributes('aria-label'))).toEqual(['个人', '工作']);
      expect(groups[0].findAll('button').map((item) => item.text())).toEqual([
        '星云（预览）',
        '月亮（未确认）',
      ]);
      expect(groups[0].get('[aria-pressed="true"]').text()).toBe('星云（预览）');
      expect(groups[1].get('button').text()).toBe('星云（预览）');
      await groups[1].get('button').trigger('click');
      expect(wrapper.emitted('update:model')).toEqual([['two']]);
      expect(menu.get('[data-field="model"]').text()).not.toContain('个人');
    } finally {
      wrapper.unmount();
    }
  });

  it('桌面悬停图标展开 Harness，点击模型名展开模型列表，窄屏点击切页', async () => {
    vi.useFakeTimers();
    const settings = useSettingsStore();
    const wrapper = mount(ComposerOptions, {
      attachTo: document.body,
      props: {
        harnessId: 'codex',
        canChangeHarness: true,
        model: null,
        effort: null,
        disabled: false,
        saving: false,
      },
    });
    try {
      expect(wrapper.getComponent(HarnessIcon).props('harness')).toBe('codex');
      await wrapper.get('[data-testid="composer-harness"]').trigger('click');
      await flushPromises();
      const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
      expect(menu.classes()).toContain('composer-options-popover');
      expect(menu.classes()).toContain('relative');
      expect(menu.classes()).toContain('w-64');
      const main = menu.get('[data-testid="composer-options-main"]');
      const harnessTrigger = menu.get('[data-field="harness"]');
      const modelTrigger = menu.get('[data-field="model"]');

      expect(harnessTrigger.getComponent(HarnessIcon).props('harness')).toBe('codex');
      (harnessTrigger.element as HTMLButtonElement).focus();
      await harnessTrigger.trigger('mouseenter');
      const subpanel = menu.get('[data-testid="composer-options-subpanel"]');
      expect(main.element.contains(subpanel.element)).toBe(false);
      expect(subpanel.classes()).toContain('absolute');
      expect(subpanel.attributes('data-side')).toBe('right');
      expect(document.activeElement).toBe(harnessTrigger.element);
      expect(menu.find('[data-field="model"]').exists()).toBe(true);
      expect(menu.find('.back').exists()).toBe(false);
      const harnessHeader = subpanel.get('[data-testid="options-subpanel-header"]');
      expect(harnessHeader.text()).toBe('Harness');
      expect(harnessHeader.find('svg').exists()).toBe(true);

      // 从图标移入紧邻的列表。
      await harnessTrigger.trigger('mouseleave');
      await subpanel.trigger('mouseenter');
      vi.advanceTimersByTime(200);
      await flushPromises();
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(true);

      expect(harnessHeader.text()).toBe('Harness');

      await subpanel.trigger('mouseleave');
      vi.advanceTimersByTime(200);
      await modelTrigger.trigger('mouseenter');
      await modelTrigger.trigger('mousemove');
      vi.advanceTimersByTime(200);
      await flushPromises();
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(false);
      await modelTrigger.trigger('click');
      const modelHeader = menu.get('[data-testid="options-subpanel-header"]');
      expect(modelHeader.text()).toBe('模型');
      expect(modelHeader.find('svg').exists()).toBe(true);

      // 点击展开的模型列表保持打开，再点收起。
      await modelTrigger.trigger('mouseleave');
      vi.advanceTimersByTime(200);
      await flushPromises();
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(true);
      await modelTrigger.trigger('click');
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(false);

      // 纯悬浮移离触发行和子卡片后延迟收起
      await harnessTrigger.trigger('mouseenter');
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(true);
      await harnessTrigger.trigger('mouseleave');
      vi.advanceTimersByTime(200);
      await flushPromises();
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(false);

      // 窄屏忽略悬浮，沿用点击与原位返回
      await wrapper.setProps({ mobile: true });
      await harnessTrigger.trigger('mouseenter');
      expect(menu.find('[data-testid="composer-options-subpanel"]').exists()).toBe(false);
      await harnessTrigger.trigger('click');
      expect(menu.find('[data-field="model"]').exists()).toBe(false);
      expect(menu.find('[data-testid="options-subpanel-header"]').exists()).toBe(false);
      expect(menu.find('.back').exists()).toBe(true);
      for (const id of settings.availableHarnessIds) {
        const option = menu.get(`[data-testid="harness-option-${id}"]`);
        expect(option.getComponent(HarnessIcon).props('harness')).toBe(
          settings.registered.get(id)?.icon_key,
        );
      }
      await menu.get('.back').trigger('click');
      await menu.get('[data-field="model"]').trigger('click');
      expect(menu.find('[data-testid="composer-options-main"]').exists()).toBe(false);
      expect(menu.get('.back').text()).toContain('模型');
    } finally {
      wrapper.unmount();
    }
  });

  it('桌面模型列表不显示搜索框，保留分页按钮；右侧极窄时避让到左侧且其他入口保留搜索框', async () => {
    const settings = useSettingsStore();
    const target = settings.registered.get('codex')!;
    target.catalog = { ...target.catalog!, next_cursor: 'more', complete: false };
    vi.stubGlobal('innerWidth', 1280);
    let mockRect = {
      x: 870,
      y: 500,
      left: 870,
      right: 1126,
      top: 500,
      bottom: 700,
      width: 256,
      height: 200,
      toJSON: () => ({}),
    };
    const origGetRect = HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: HTMLElement,
    ) {
      if (this.getAttribute('data-testid') === 'composer-options') return mockRect as DOMRect;
      if (this.getAttribute('data-field') === 'harness') {
        return new DOMRect(mockRect.left + 7, mockRect.top + 7, 52, 54);
      }
      if (this.getAttribute('data-field') === 'model') {
        return {
          x: mockRect.left + 6,
          y: mockRect.top + 56,
          left: mockRect.left + 6,
          right: mockRect.right - 6,
          top: mockRect.top + 56,
          bottom: mockRect.top + 98,
          width: 244,
          height: 42,
          toJSON: () => ({}),
        } as DOMRect;
      }
      return origGetRect.call(this);
    });

    const wrapper = mount(ComposerOptions, {
      attachTo: document.body,
      props: {
        mobile: false,
        harnessId: 'codex',
        canChangeHarness: true,
        model: null,
        effort: null,
        disabled: false,
        saving: false,
      },
    });
    const standalone = mount(ModelPages, { props: { harnessId: 'codex' } });
    try {
      expect(standalone.find('input[type="search"]').exists()).toBe(true);
      await wrapper.get('[data-testid="composer-harness"]').trigger('click');
      await flushPromises();
      const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
      const icon = menu.get('[data-field="harness"]');
      await icon.trigger('mouseenter');
      // 主菜单右侧不足 180px，图标右侧仍能容纳完整列表。
      expect(menu.get('[data-testid="composer-options-subpanel"]').attributes('data-side')).toBe('right');
      wrapper.vm.escape(new Event('keydown'));
      await flushPromises();
      await menu.get('[data-field="model"]').trigger('click');
      const subpanel = menu.get('[data-testid="composer-options-subpanel"]');
      expect(subpanel.attributes('data-side')).toBe('left');
      expect((subpanel.element as HTMLElement).style.transformOrigin).toBe('right calc(100% - 123px)');
      expect(subpanel.find('input[type="search"]').exists()).toBe(false);
      expect(subpanel.text()).toContain('加载更多模型');

      // 右侧仍有 224px（如 1440px 开左栏）时仍保持在右侧并收窄宽度
      mockRect = {
        x: 940,
        y: 500,
        left: 940,
        right: 1196,
        top: 500,
        bottom: 700,
        width: 256,
        height: 200,
        toJSON: () => ({}),
      };
      vi.stubGlobal('innerWidth', 1440);
      window.dispatchEvent(new Event('resize'));
      await flushPromises();
      expect(subpanel.attributes('data-side')).toBe('right');
      expect((subpanel.element as HTMLElement).style.width).toBe('224px');
      expect((subpanel.element as HTMLElement).style.transformOrigin).toBe('left calc(100% - 123px)');
    } finally {
      standalone.unmount();
      wrapper.unmount();
    }
  });

  it('滑块按原值忽略大小写排序，保留默认项、标签和提交值', async () => {
    const efforts = [
      { value: 'high', label: '高' },
      { value: 'default', label: '模型默认' },
      { value: 'low', label: '低' },
      { value: 'None', label: '关闭' },
    ];
    const wrapper = mount(ComposerEffort, {
      props: {
        model: {
          id: 'toggle',
          label: 'Toggle',
          available: true,
          supports_effort: true,
          efforts,
          default_effort: 'default',
        },
        effort: null,
        disabled: false,
        saving: false,
      },
    });
    try {
      const slider = wrapper.get<HTMLInputElement>('input[type="range"]');
      expect(slider.element.value).toBe('0');
      expect(slider.attributes('aria-valuetext')).toBe('模型默认');
      slider.element.value = '1';
      await slider.trigger('input');
      expect(wrapper.get('.effort').text()).toContain('关闭');
      expect(wrapper.get('.handle').text()).toBe('');
      expect(wrapper.emitted('select')).toBeUndefined();
      await slider.trigger('change');
      await wrapper.setProps({ effort: 'None' });
      expect(slider.element.value).toBe('1');
      expect(slider.attributes('aria-valuetext')).toBe('关闭');
      await slider.setValue(slider.element.max);
      expect(wrapper.emitted('select')).toEqual([['None'], ['high']]);
      expect(efforts.at(-1)?.value).toBe('None');
    } finally {
      wrapper.unmount();
    }
  });

  it('AC-37 · 长列表按统一顺序展示，未知档位保持原序，允许默认在中间和选择末档', async () => {
    const known =
      'default adaptive between_tools off none minimal low medium high xhigh max ultra persistent'.split(' ');
    const custom = Array.from({ length: 65 }, (_, i) => ({
      value: '阶段 ' + i,
      label: '思考 ' + i,
    }));
    const efforts = [...custom, ...known.map((value) => ({ value, label: value })).reverse()];
    const base = useSettingsStore().modelsFor('codex')[0];
    const wrapper = mount(ComposerEffort, {
      props: {
        model: { ...base, supports_effort: true, efforts, default_effort: efforts[12].value },
        effort: null,
        disabled: false,
        saving: false,
      },
    });
    try {
      const select = wrapper.get<HTMLSelectElement>('select');
      expect(Array.from(select.element.options, (option) => option.textContent)).toEqual([
        ...known,
        ...custom.map((option) => option.label),
      ]);
      expect(select.element.selectedOptions[0].textContent).toBe('思考 12');
      await select.setValue(String(efforts.length - 1));
      expect(wrapper.emitted('select')).toEqual([['阶段 64']]);
      await wrapper.setProps({ effort: '失效档' });
      await wrapper.get('button').trigger('click');
      expect(wrapper.emitted('select')?.at(-1)).toEqual([null]);
    } finally {
      wrapper.unmount();
    }
  });

  it('缺失强度时定位滑块，支持选第一档，固定模型不显示滑块', async () => {
    const wrapper = mount(ComposerOptions, {
      attachTo: document.body,
      props: {
        harnessId: 'codex',
        canChangeHarness: false,
        model: 'gpt-6-luna',
        effort: null,
        disabled: false,
        saving: false,
      },
    });
    try {
      wrapper.vm.openPicker('effort');
      await flushPromises();
      const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
      const slider = menu.get('input[type="range"]');
      expect(document.activeElement).toBe(slider.element);
      await slider.trigger('click');
      expect(wrapper.emitted('update:effort')).toEqual([['low']]);
      await wrapper.setProps({ model: 'codex-mini-fast' });
      expect(menu.find('input[type="range"]').exists()).toBe(false);
    } finally {
      wrapper.unmount();
    }
  });
});
