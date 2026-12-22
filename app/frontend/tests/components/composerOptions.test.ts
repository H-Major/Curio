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

  it('AC-37 · 原生默认可以位于中间，长列表可以直接选到末档', async () => {
    const efforts = Array.from({ length: 65 }, (_, i) => ({
      value: '阶段 ' + i,
      label: '思考 ' + i,
    }));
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
      expect(select.element.selectedOptions[0].textContent).toBe('思考 12');
      await select.setValue('64');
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
