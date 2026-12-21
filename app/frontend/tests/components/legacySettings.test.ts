import { nextTick } from 'vue';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import CodexLogin from '@/components/CodexLogin.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import { useSettingsStore } from '@/stores';

describe('单用户模拟设置与登录', () => {
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it('SettingsModal model tab switches response_verbosity presets and persists global setting', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();
      expect(store.globalSettings.response_verbosity).toBe('balanced');

      const wrapper = mount(SettingsModal, {
        props: { open: true },
        global: { stubs: { Teleport: true } },
      });

      await wrapper
        .findAll('nav button')
        .find((b) => b.text().includes('模型与搜索'))!
        .trigger('click');
      await flushPromises();
      expect(wrapper.get('[data-testid="active-verbosity-label"]').text()).toBe('均衡');

      await wrapper.get('[data-testid="verbosity-option-concise"]').trigger('click');
      await flushPromises();
      expect(store.globalSettings.response_verbosity).toBe('concise');
      expect(wrapper.get('[data-testid="active-verbosity-label"]').text()).toBe('简洁');

      await wrapper.get('[data-testid="verbosity-option-detailed"]').trigger('click');
      await flushPromises();
      expect(store.globalSettings.response_verbosity).toBe('detailed');
      expect(wrapper.get('[data-testid="active-verbosity-label"]').text()).toBe('详尽');

      await store.resetGlobalSettingsToDefault();
      expect(store.globalSettings.response_verbosity).toBe('balanced');

      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('Codex 连接和模型同页可见，折叠总组与切换分类保留路径草稿', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const settings = useSettingsStore();
      await settings.init();
      const wrapper = mount(SettingsModal, { props: { open: true } });
      const dialog = new DOMWrapper(document.body).get('[role="dialog"][aria-label="设置"]');
      const group = dialog.get('[aria-controls="harness-settings-tabs"]');
      const tabs = dialog.findAll('#harness-settings-tabs > button');
      expect(tabs.map((el) => el.text())).toEqual([
        'Codex',
        'OpenCode',
        'Antigravity',
        'DeepSeek Harness',
      ]);
      expect(dialog.find('#harness-settings-tabs [aria-expanded]').exists()).toBe(false);
      const child = tabs[0];
      const selected = () => dialog.findAll('nav [aria-current="page"]').map((b) => b.text());
      expect(group.text()).toBe('Harness 设置');
      expect(group.attributes('aria-expanded')).toBe('true');
      expect(child.isVisible()).toBe(true);
      await group.trigger('click');
      expect(group.attributes('aria-expanded')).toBe('false');
      expect(child.isVisible()).toBe(false);
      await group.trigger('click');
      expect(group.attributes('aria-expanded')).toBe('true');
      expect(child.text()).toBe('Codex');
      expect(child.isVisible()).toBe(true);
      await child.trigger('click');
      await flushPromises();
      expect(selected()).toEqual(['Codex']);
      expect(dialog.get('main h2').text()).toBe('Codex');
      expect(dialog.findAll('main [data-section] > header h3').map((el) => el.text())).toEqual([
        '连接',
        '模型',
      ]);
      expect(dialog.text()).toContain('重新检测');
      const path = '#codex-program-path';
      await dialog.get(path).setValue('/example/bin/codex');
      await dialog.get('#codex-acp-path').setValue('/example/bin/acp');
      await dialog
        .findAll('button')
        .find((b) => b.text() === '查看模型')!
        .trigger('click');
      expect(document.activeElement).toBe(dialog.get('#harness-models').element);
      expect(dialog.get('[data-testid="codex-model-settings"]').text()).toContain('显示的模型');
      expect(dialog.get(path).isVisible()).toBe(true);
      expect(selected()).toEqual(['Codex']);
      expect(dialog.text()).toContain('默认模型与思考强度');
      await group.trigger('click');
      expect(child.isVisible()).toBe(false);
      expect(selected()).toEqual(['Harness 设置']);
      await dialog
        .findAll('nav button')
        .find((b) => b.text() === '模型与搜索')!
        .trigger('click');
      await dialog
        .findAll('button')
        .find((b) => b.text().startsWith('前往 Codex 设置'))!
        .trigger('click');
      await flushPromises();
      expect(child.isVisible()).toBe(true);
      expect(selected()).toEqual(['Codex']);
      expect(document.activeElement).toBe(dialog.get('#harness-models').element);
      await dialog
        .findAll('nav button')
        .find((b) => b.text() === '输入')!
        .trigger('click');
      await child.trigger('click');
      expect((dialog.get(path).element as HTMLInputElement).value).toBe('/example/bin/codex');
      expect(dialog.get<HTMLInputElement>('#codex-acp-path').element.value).toBe(
        '/example/bin/acp',
      );
      await flushPromises();
      await dialog.findAll('form')[0].trigger('submit');
      await flushPromises();
      await dialog.findAll('form')[1].trigger('submit');
      await flushPromises();
      const saved = await mock.api.codex({ action: 'status' });
      expect(saved.program.manual_path).toBe('/example/bin/codex');
      expect(saved.adapter.manual_path).toBe('/example/bin/acp');
      expect(settings.globalSettings.codex_path).toBe('');
      expect(settings.globalSettings.acp_adapter_path).toBe('');
      await dialog.get(path).setValue('/unsaved');
      await child.trigger('click');
      await wrapper.setProps({ open: false });
      await wrapper.setProps({ open: true });
      await flushPromises();
      const reopened = new DOMWrapper(document.body);
      expect(
        reopened.get('[aria-controls="harness-settings-tabs"]').attributes('aria-expanded'),
      ).toBe('true');
      expect(reopened.get<HTMLInputElement>(path).element.value).toBe('/example/bin/codex');
      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('Codex 无模型时可从模型区前往连接区登录和重新检测', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.models = [];
    mock.state.capabilities.auth_status = 'unauthenticated';
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      await useSettingsStore().init();
      const wrapper = mount(SettingsModal, { props: { open: true } });
      const dialog = new DOMWrapper(document.body).get('[role="dialog"][aria-label="设置"]');
      await dialog.get('#harness-settings-tabs button').trigger('click');
      expect(dialog.text()).toContain('暂无模型');
      expect(dialog.find('[data-testid="model-picker-trigger"]').exists()).toBe(false);
      await dialog
        .findAll('button')
        .find((b) => b.text() === '前往连接')!
        .trigger('click');
      expect(dialog.get('#harness-settings-tabs [aria-current="page"]').text()).toBe('Codex');
      expect(document.activeElement).toBe(dialog.get('#harness-connection').element);
      await flushPromises();
      expect(dialog.text()).toContain('未登录');
      expect(dialog.text()).toContain('重新检测');
      expect(dialog.find('[data-testid="codex-model-settings"]').exists()).toBe(true);
      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('SettingsModal network tab displays lan_urls and toggles lan_access_enabled', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.lan_urls = ['http://192.168.1.10:5173'];
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();
      expect(store.globalSettings.lan_access_enabled).toBe(true);

      const wrapper = mount(SettingsModal, {
        props: { open: true },
        global: { stubs: { Teleport: true } },
      });

      await wrapper
        .findAll('nav button')
        .find((b) => b.text().includes('局域网访问'))!
        .trigger('click');
      await flushPromises();

      const urlsBox = wrapper.get('[data-testid="lan-urls-box"]');
      expect(wrapper.text()).not.toMatch(/免密码|可信设备|API 费用/);
      expect(urlsBox.text()).toContain('http://192.168.1.10:5173');
      expect(urlsBox.text()).toContain('已开放');

      const switchBtn = wrapper.get('[data-testid="lan-access-switch"]');
      expect(switchBtn.attributes('aria-checked')).toBe('true');
      await switchBtn.trigger('click');
      await flushPromises();
      await nextTick();

      expect(store.globalSettings.lan_access_enabled).toBe(false);
      expect(wrapper.get('[data-testid="lan-access-switch"]').attributes('aria-checked')).toBe(
        'false',
      );
      expect(wrapper.get('[data-testid="lan-urls-box"]').text()).toContain('已关闭');

      await wrapper.get('[data-testid="lan-access-switch"]').trigger('click');
      await flushPromises();
      await nextTick();
      expect(store.globalSettings.lan_access_enabled).toBe(true);
      expect(wrapper.get('[data-testid="lan-access-switch"]').attributes('aria-checked')).toBe(
        'true',
      );

      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('CodexLogin prompts to reuse host credentials when unauthenticated and supports reuse or fresh login', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.auth_status = 'unauthenticated';
    mock.state.capabilities.host_login_available = true;
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();

      const wrapper = mount(CodexLogin, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await nextTick();

      expect(wrapper.text()).not.toContain('是否直接使用这个登录状态？');
      await wrapper.get('[data-testid="codex-login-btn"]').trigger('click');
      await flushPromises();
      expect(wrapper.text()).toContain('检测到本机已有 Codex 登录');
      expect(wrapper.text()).toContain('是否直接使用这个登录状态？');
      expect(wrapper.text()).toContain(
        '如果直接使用，电脑上原有的 Codex 退出登录时，CurioTree 里也会跟着失效。',
      );
      expect(wrapper.text()).not.toContain('不复制凭据文件');
      const confirmBtn = wrapper.findAll('button').find((b) => b.text().includes('直接使用'));
      expect(confirmBtn).toBeDefined();
      await confirmBtn!.trigger('click');
      await flushPromises();
      await nextTick();

      expect(store.capabilities?.auth_status).toBe('authenticated');
      expect(store.capabilities?.auth_mode).toBe('reuse');
      expect(wrapper.text()).not.toContain('检测到本机已有 Codex 登录');
      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }

    // Declining reuse closes prompt and triggers new login in app directory
    setActivePinia(createPinia());
    const mock2 = new MockCurioServer({ persist: false });
    mock2.state.capabilities.auth_status = 'unauthenticated';
    mock2.state.capabilities.host_login_available = true;
    let startedLogin = 0;
    const origCodexLogin = mock2.api.codexLogin.bind(mock2.api);
    mock2.api.codexLogin = async (action) => {
      if (action === 'start') startedLogin += 1;
      return origCodexLogin(action);
    };
    setTransportForTest({ api: mock2.api, ws: mock2.ws });
    try {
      const store2 = useSettingsStore();
      await store2.init();
      const wrapper2 = mount(CodexLogin, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await nextTick();

      expect(wrapper2.text()).not.toContain('是否直接使用这个登录状态？');
      await wrapper2.get('[data-testid="codex-login-btn"]').trigger('click');
      await flushPromises();
      const declineBtn = wrapper2.findAll('button').find((b) => b.text().includes('重新独立登录'));
      expect(declineBtn).toBeDefined();
      await declineBtn!.trigger('click');
      await flushPromises();

      expect(startedLogin).toBe(1);
      expect(wrapper2.text()).not.toContain('检测到本机已有 Codex 登录');
      wrapper2.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('CodexLogin displays device auth code and opens authorization page on user click', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.auth_status = 'unauthenticated';
    mock.state.capabilities.host_login_available = false;
    let polls = 0;
    mock.api.codexLogin = async (action) => {
      if (action === 'cancel') return { state: 'idle', url: null, code: null };
      polls += 1;
      if (polls === 1) return { state: 'pending', url: null, code: null };
      if (polls === 2) {
        return {
          state: 'pending',
          url: 'https://auth.openai.com/codex/device',
          code: '37HP-61IC0',
        };
      }
      return { state: 'complete', url: null, code: null };
    };
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();
      const wrapper = mount(CodexLogin, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await nextTick();

      await wrapper.get('[data-testid="codex-login-btn"]').trigger('click');
      await flushPromises();
      await new Promise((r) => setTimeout(r, 600));
      await flushPromises();
      await nextTick();

      expect(wrapper.get('[data-testid="codex-device-code"]').text()).toBe('37HP-61IC0');
      await wrapper.get('[data-testid="codex-copy-open-btn"]').trigger('click');
      expect(openSpy).toHaveBeenCalledWith(
        'https://auth.openai.com/codex/device',
        '_blank',
        'noopener,noreferrer',
      );

      await wrapper
        .findAll('button')
        .find((b) => b.text().trim() === '取消')!
        .trigger('click');
      await flushPromises();
      wrapper.unmount();
    } finally {
      openSpy.mockRestore();
      setTransportForTest(null);
    }
  });
});
