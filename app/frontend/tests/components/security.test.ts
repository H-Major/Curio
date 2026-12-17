import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import SecuritySettings from '@/components/modals/SecuritySettings.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import type { SandboxState } from '@/types/sandbox';

const mode = 'select[aria-label="Harness 系统沙箱"]';
const source = 'select[aria-label="沙箱组件下载线路"]';

describe('HS-02 安全设置', () => {
  let server: MockCurioServer;
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
    server = new MockCurioServer({ persist: false });
    setTransportForTest({ api: server.api, ws: server.ws });
  });
  afterEach(() => {
    server.clearAllTimers();
    vi.restoreAllMocks();
    vi.useRealTimers();
    setTransportForTest(null);
  });

  it('导航位于 Harness 与局域网之间，本机按需加载，保存选择与安装互不覆盖', async () => {
    const api = vi.spyOn(server.api, 'sandbox');
    const modal = mount(SettingsModal, { props: { open: true } });
    try {
      const body = new DOMWrapper(document.body);
      const buttons = body.findAll('nav button');
      const labels = buttons.map((btn) => btn.text());
      expect(labels.indexOf('安全')).toBeGreaterThan(labels.indexOf('Harness 设置'));
      expect(labels.indexOf('安全') + 1).toBe(labels.indexOf('局域网访问'));
      expect(api).not.toHaveBeenCalled();
      await buttons[labels.indexOf('安全')].trigger('click');
      await vi.dynamicImportSettled();
      await flushPromises();
      expect(body.findAll(mode)).toHaveLength(1);
      expect(body.get<HTMLSelectElement>(mode).element.value).toBe('auto');
      expect(body.get<HTMLSelectElement>(source).element.value).toBe('domestic_first');
      expect(body.text()).toContain('局域网调用 · 已暂停');
      await body.get(mode).setValue('off');
      await flushPromises();
      await body.get(source).setValue('official');
      await flushPromises();
      await body
        .findAll('button')
        .find((btn) => btn.text() === '一键安装 Bubblewrap')!
        .trigger('click');
      await flushPromises();
      expect(body.text()).toContain('安装完成，复检通过');
      expect(body.get<HTMLSelectElement>(mode).element.value).toBe('off');
      expect(body.text()).toContain('隔离解析不可用');
      await body.get(mode).setValue('auto');
      await flushPromises();
      expect(body.text()).toContain('新任务在沙箱中运行');
      expect(body.text()).toContain('由 Codex 自行管理');
      expect(body.text()).not.toContain('直接运行时');
    } finally {
      modal.unmount();
    }
  });

  it('保存失败回滚，晚到的状态不覆盖当前选择，离开页面停止轮询', async () => {
    vi.useFakeTimers();
    const api = vi.spyOn(server.api, 'sandbox');
    const panel = mount(SecuritySettings);
    await flushPromises();
    const prior = await server.api.sandbox({ action: 'status' });
    api.mockRejectedValueOnce(new Error('synthetic secret'));
    await panel.get(mode).setValue('off');
    await flushPromises();
    expect(panel.get<HTMLSelectElement>(mode).element.value).toBe('auto');
    expect(panel.get('[role=alert]').text()).toContain('已恢复原选择');
    expect(panel.text()).not.toContain('synthetic secret');
    let complete: (value: SandboxState) => void = () => {};
    api.mockReturnValueOnce(new Promise((resolve) => (complete = resolve)));
    await vi.advanceTimersByTimeAsync(2500);
    await panel.get(mode).setValue('off');
    await flushPromises();
    complete(prior);
    await flushPromises();
    expect(panel.get<HTMLSelectElement>(mode).element.value).toBe('off');
    panel.unmount();
    const calls = api.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10000);
    expect(api.mock.calls).toHaveLength(calls);
  });

  it('显示切换中的任务数，只允许取消下载，重新打开读取共享任务', async () => {
    vi.useFakeTimers();
    const state = await server.api.sandbox({ action: 'status' });
    state.harnesses[0].sandbox_tasks = 2;
    state.installation = {
      stage: 'downloading',
      source: 'domestic',
      total: 200,
      downloaded: 50,
      cancellable: true,
      error: null,
    };
    const api = vi.spyOn(server.api, 'sandbox').mockResolvedValueOnce(state);
    const panel = mount(SecuritySettings);
    await flushPromises();
    expect(panel.text()).toContain('2 个任务在沙箱中运行');
    expect(panel.text()).toContain('新任务直接运行');
    expect(panel.get('progress').attributes('value')).toBe('50');
    expect(panel.text()).not.toContain('一键安装');
    await panel
      .findAll('button')
      .find((btn) => btn.text() === '取消下载')!
      .trigger('click');
    await flushPromises();
    expect(api).toHaveBeenLastCalledWith({ action: 'install/cancel' });
    panel.unmount();
    state.installation.stage = 'installing';
    state.installation.cancellable = false;
    api.mockResolvedValueOnce(state);
    const restored = mount(SecuritySettings);
    await flushPromises();
    expect(restored.text()).toContain('安装中');
    expect(restored.text()).not.toContain('取消下载');
    restored.unmount();
  });

  it('无法读取策略时明确要求本机重新选择，修复后显示存活进程', async () => {
    const snapshot = await server.api.sandbox({ action: 'status' });
    snapshot.harnesses[0].reason = 'PREFERENCES_INVALID';
    snapshot.harnesses[0].next_run = 'blocked';
    const api = vi.spyOn(server.api, 'sandbox').mockResolvedValueOnce(snapshot);
    const panel = mount(SecuritySettings);
    await flushPromises();
    expect(panel.get<HTMLSelectElement>(mode).element.value).toBe('');
    expect(panel.get<HTMLSelectElement>(source).element.disabled).toBe(true);
    expect(panel.text()).toContain('请重新选择运行方式');
    const restored = structuredClone(snapshot);
    restored.harnesses[0].reason = null;
    restored.harnesses[0].next_run = 'direct';
    restored.harnesses[0].direct_processes = 1;
    api.mockResolvedValueOnce(restored);
    await panel.get(mode).setValue('auto');
    await flushPromises();
    expect(api).toHaveBeenLastCalledWith({ action: 'save', data: { mode: 'auto' } });
    expect(panel.text()).toContain('1 个进程直接运行');
    expect(panel.get<HTMLSelectElement>(source).element.disabled).toBe(false);
    panel.unmount();
  });

  it('macOS 不兼容时保留程序选择，只提供重新检测', async () => {
    const snapshot = await server.api.sandbox({ action: 'status' });
    snapshot.platform = 'macos';
    snapshot.component = {
      status: 'incompatible',
      name: 'App Sandbox',
      installable: false,
      reason: 'PROGRAM_INCOMPATIBLE',
    };
    vi.spyOn(server.api, 'sandbox').mockResolvedValueOnce(snapshot);
    const panel = mount(SecuritySettings);
    await flushPromises();
    expect(panel.text()).toContain('当前程序暂不支持 App Sandbox');
    expect(panel.findAll('button').map((button) => button.text())).toEqual(['重新检测']);
    panel.unmount();
  });
});
