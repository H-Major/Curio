import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import ComposerOptions from '@/components/workspace/ComposerOptions.vue';
import ComposerEffort from '@/components/workspace/ComposerEffort.vue';
import { useSettingsStore } from '@/stores/settings';
import { workspaceFixture } from '../workspaceFixture';

describe('ComposerOptions', () => {
  workspaceFixture();

  it('显示当前 Harness 和每个候选项对应的图标', async () => {
    const settings = useSettingsStore();
    const wrapper = mount(ComposerOptions, {
      attachTo: document.body,
      props: {
        harnessId: 'codex',
        canChangeHarness: true,
        model: null,
        effort: null,
        verbosity: 'balanced',
        disabled: false,
        saving: false,
      },
    });
    try {
      expect(wrapper.getComponent(HarnessIcon).props('harness')).toBe('codex');
      await wrapper.get('[data-testid="composer-harness"]').trigger('click');
      await flushPromises();
      const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
      await menu.get('[data-field="harness"]').trigger('click');
      const main = menu.get('[data-testid="composer-options-main"]');
      const subpanel = menu.get('[data-testid="composer-options-subpanel"]');
      expect(main.element.contains(subpanel.element)).toBe(false);
      expect(menu.find('[data-field="model"]').exists()).toBe(true);
      expect(menu.find('.back').exists()).toBe(false);
      const harnessHeader = subpanel.get('[data-testid="options-subpanel-header"]');
      expect(harnessHeader.text()).toBe('Harness');
      expect(harnessHeader.find('svg').exists()).toBe(true);
      await menu.get('[data-field="model"]').trigger('click');
      const modelHeader = menu.get('[data-testid="options-subpanel-header"]');
      expect(modelHeader.text()).toBe('模型');
      expect(modelHeader.find('svg').exists()).toBe(true);
      await menu.get('[data-field="harness"]').trigger('click');
      await wrapper.setProps({ mobile: true });
      expect(menu.find('[data-field="model"]').exists()).toBe(false);
      expect(menu.find('[data-testid="options-subpanel-header"]').exists()).toBe(false);
      expect(menu.find('.back').exists()).toBe(true);
      for (const id of settings.availableHarnessIds) {
        const option = menu.get(`[data-testid="harness-option-${id}"]`);
        expect(option.getComponent(HarnessIcon).props('harness')).toBe(
          settings.registered.get(id)?.icon_key,
        );
      }
    } finally {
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
      await slider.setValue('1');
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
        verbosity: 'balanced',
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
