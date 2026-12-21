import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import AntigravitySettings from '@/components/modals/antigravity/AntigravitySettings.vue';
import DshSettings from '@/components/modals/dsh/DshSettings.vue';
import * as navigation from '@/composables/useConnectionSettings';
import { useSettingsStore } from '@/stores';

let server: MockCurioServer;
let settings: ReturnType<typeof useSettingsStore>;

beforeEach(async () => {
  vi.spyOn(navigation, 'localClient').mockReturnValue(false);
  setActivePinia(createPinia());
  server = new MockCurioServer({ persist: false });
  setTransportForTest(server);
  settings = useSettingsStore();
  await settings.init();
});

afterEach(() => {
  server.clearAllTimers();
  setTransportForTest(null);
  vi.restoreAllMocks();
});

async function connect(harness: 'antigravity' | 'dsh') {
  const data = { alias: '工作', key: 'example-only' };
  await server.api[harness]({ action: 'program', data: { path: '/mock/bin/' + harness } });
  if (harness === 'dsh') {
    await server.api.dsh({ action: 'connections', data: { kind: 'api_key', ...data } });
  } else {
    await server.api.antigravity({ action: 'connections', data });
  }
  await settings.refreshCapabilities();
}

it.each(['antigravity', 'dsh'] as const)('从其他设备管理 %s 连接、版本和模型', async (harness) => {
  await connect(harness);
  const manage = vi.spyOn(server.api, harness);
  const versions = vi.spyOn(server.api, 'versions');
  const panel = mount(harness === 'dsh' ? DshSettings : AntigravitySettings);
  const button = (text: string) => panel.findAll('button').find((b) => b.text() === text)!;
  try {
    await flushPromises();
    expect(panel.text()).not.toContain('请在运行 CurioTree 的电脑上管理');
    expect(panel.text()).toContain('此处的「本机」');
    expect(manage).toHaveBeenCalledWith({ action: 'status' });
    expect(versions).toHaveBeenCalledWith(harness, { action: 'status' });
    await button('检查更新').trigger('click');
    await flushPromises();
    expect(versions).toHaveBeenCalledWith(harness, {
      action: 'check',
      data: { trigger: 'manual' },
    });
    await button('重新检测').trigger('click');
    await flushPromises();
    expect(manage).toHaveBeenCalledWith({ action: 'check' });
    await settings.recheckConnection(harness);
    expect(manage.mock.calls.filter(([cmd]) => cmd.action === 'check')).toHaveLength(2);
    await panel
      .get<HTMLInputElement>('[data-section="models"] input[type=checkbox]')
      .setValue(false);
    await flushPromises();
    expect(settings.modelsFor(harness)).toHaveLength(1);
    expect(button('设为默认').attributes('disabled')).toBeUndefined();
  } finally {
    panel.unmount();
  }
});

it('沙箱暂停时设置页允许修改默认值，问答和样例验证仍不可用', async () => {
  await connect('dsh');
  const state = await server.api.dsh({ action: 'status' });
  const models = settings.harness('dsh')!.models;
  vi.spyOn(server.api, 'dsh').mockResolvedValue({
    ...state,
    lan_paused: true,
    paused_models: models,
  });
  const capabilities = await server.api.getCapabilities();
  capabilities.harnesses!.find((h) => h.harness_id === 'dsh')!.models = [];
  vi.spyOn(server.api, 'getCapabilities').mockResolvedValue(capabilities);
  const panel = mount(DshSettings);
  try {
    await flushPromises();
    expect(panel.text()).toContain('仍可以调整模型');
    const buttons = panel.findAll('button');
    expect(buttons.find((b) => b.text() === '测试模型')!.attributes('disabled')).toBeDefined();
    await buttons.find((b) => b.text() === '设为默认')!.trigger('click');
    await flushPromises();
    expect(settings.globalSettings.harness_preferences?.dsh?.model).toBe(models[0].id);
    expect(settings.modelsFor('dsh')).toHaveLength(0);
  } finally {
    panel.unmount();
  }
});
