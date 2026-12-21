import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import PublicDomainSettings from '@/components/modals/PublicDomainSettings.vue';
import { useSettingsStore } from '@/stores/settings';

let server: MockCurioServer;
enableAutoUnmount(afterEach);
beforeEach(() => {
  setActivePinia(createPinia());
  server = new MockCurioServer({ persist: false });
  setTransportForTest({ api: server.api, ws: server.ws });
});
afterEach(() => {
  server.clearAllTimers();
  vi.restoreAllMocks();
  setTransportForTest(null);
});

it('本机打开分类后才读名单，支持粘贴 HTTPS 地址、编辑、取消和确认删除', async () => {
  const api = vi.spyOn(server.api, 'publicDomains');
  mount(SettingsModal, { props: { open: true } });
  const body = new DOMWrapper(document.body);
  const click = async (label: string) => {
    await body
      .findAll('button')
      .find((btn) => btn.text() === label)!
      .trigger('click');
    await flushPromises();
  };
  expect(api).not.toHaveBeenCalled();
  await click('公网域名');
  await vi.dynamicImportSettled();
  await flushPromises();
  expect(api).toHaveBeenCalledTimes(1);
  const input = body.get<HTMLInputElement>('#public-domain');
  const submit = async (name: string) => {
    await input.setValue(name);
    await body.get('form').trigger('submit');
    await flushPromises();
  };
  for (const invalid of [
    '*.example.org',
    '.example.org',
    'example.org/path',
    'http://foo.org',
    '127.0.0.1',
    'foo.localhost',
    'user@example.org',
  ]) {
    await submit(invalid);
    expect(body.text()).toContain('请填写完整域名');
  }
  expect(api).toHaveBeenCalledTimes(1);
  await submit(' https://Chat.Example.org/ ');
  expect(api).toHaveBeenLastCalledWith({ previous: [], domains: ['chat.example.org'] });
  await submit('CHAT.EXAMPLE.ORG');
  expect(body.text()).toContain('此域名已添加');
  await click('修改');
  expect(input.element.value).toBe('chat.example.org');
  await click('取消');
  expect(input.element.value).toBe('');
  await click('修改');
  await submit('new.example.org');
  expect(api).toHaveBeenLastCalledWith({
    previous: ['chat.example.org'],
    domains: ['new.example.org'],
  });
  expect(JSON.stringify([useSettingsStore().$state, localStorage, server.state])).not.toContain(
    'new.example.org',
  );
  await click('删除');
  await click('取消');
  expect(body.text()).toContain('new.example.org');
  await click('删除');
  await body
    .findAll('[aria-label="删除公网域名？"] button')
    .find((btn) => btn.text() === '删除')!
    .trigger('click');
  await flushPromises();
  expect(body.text()).toContain('尚未添加公网域名');
});

it('保存冲突不覆盖其他标签页，重新读取后显示最新状态', async () => {
  useSettingsStore().globalSettings.lan_access_enabled = false;
  const panel = mount(PublicDomainSettings);
  await flushPromises();
  expect(panel.text()).toContain('远程访问目前是关闭的');
  await server.api.publicDomains({ previous: [], domains: ['new.example.org'] });
  const input = panel.get<HTMLInputElement>('input');
  await input.setValue('stale.example.org');
  await panel.get('form').trigger('submit');
  await flushPromises();
  expect(panel.text()).toContain('域名列表刚被修改过');
  expect(input.element.value).toBe('stale.example.org');
  await panel.get('[role="alert"] button').trigger('click');
  await flushPromises();
  expect(panel.text()).toContain('new.example.org');
});
