import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { defineComponent, ref } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useSettingsStore } from '@/stores';
import * as navigation from '@/composables/useConnectionSettings';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import ProgramVersions from '@/components/modals/ProgramVersions.vue';
import ProgramProgress from '@/components/modals/ProgramProgress.vue';
import CodexConnectionSettings from '@/components/modals/CodexConnectionSettings.vue';
import OpenCodeSettings from '@/components/modals/opencode/OpenCodeSettings.vue';
import type { VersionSnapshot } from '@/types/versions';
import type { OpenCodeState } from '@/types/opencode';

describe('HV 连接页的程序版本与下载', () => {
  let server: MockCurioServer;
  let state: OpenCodeState;
  let info: VersionSnapshot;
  let panel: VueWrapper;
  const update = 'e'.repeat(64);
  const rollback = 'a'.repeat(64);
  const button = (name: string) => {
    const result = panel.findAll('button').find((b) => b.text() === name);
    if (!result) throw Error('缺少按钮 ' + name);
    return result;
  };

  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(createPinia());
    server = new MockCurioServer({ persist: false });
    setTransportForTest({ api: server.api, ws: server.ws });
    await useSettingsStore().init();
    state = await server.api.opencode({ action: 'status' });
    info = await server.api.versions('opencode', { action: 'status' });
    info.last_success = 1780800000;
    info.update = {
      action_id: update,
      versions: { opencode: '2.6.0' },
      download_size: 134217728,
      reversible: true,
    };
    info.recommended = { opencode: '2.6.0' };
    info.rollback = {
      action_id: rollback,
      versions: { opencode: '2.5.0' },
      download_size: 0,
      reversible: true,
    };
    info.rollback_error = null;
    vi.spyOn(server.api, 'versions').mockImplementation(async () => structuredClone(info));
  });

  afterEach(() => {
    panel?.unmount();
    server.clearAllTimers();
    setTransportForTest(null);
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  function calls() {
    return vi
      .mocked(server.api.versions)
      .mock.calls.map(([, cmd]) => cmd)
      .filter((cmd) => cmd.action !== 'status');
  }

  async function show() {
    panel = mount(ProgramVersions, {
      props: { harness: 'opencode', state, disabled: false, installing: false },
    });
    await flushPromises();
  }

  it('从设置进入连接页不读取备份，进入数据分组且会话就绪后才读取', async () => {
    const store = useSettingsStore();
    store.isInitialized = false;
    const backups = vi.spyOn(store, 'loadBackups').mockResolvedValue([]);
    panel = mount(SettingsModal, { props: { open: false, connectionTarget: 'codex' } });
    await panel.setProps({ open: true });
    await flushPromises();
    expect(backups).not.toHaveBeenCalled();
    const dialog = new DOMWrapper(document.body).get('[role="dialog"][aria-label="设置"]');
    const data = dialog.findAll('nav button').find((item) => item.text() === '数据备份与恢复');
    expect(data).toBeDefined();
    await data!.trigger('click');
    expect(backups).not.toHaveBeenCalled();
    store.isInitialized = true;
    await flushPromises();
    expect(backups).toHaveBeenCalledOnce();
  });

  it('打开 Harness 页只自动检查一次，定位提供商和轮询均不重复检查', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    panel = mount(SettingsModal, { props: { open: true, connectionTarget: 'opencode' } });
    await vi.dynamicImportSettled();
    await flushPromises();
    const dialog = new DOMWrapper(document.body).get('[role="dialog"][aria-label="设置"]');
    const click = (label: string) =>
      dialog.findAll('button').find((b) => b.text() === label)!.trigger('click');
    await click('添加提供商');
    expect(document.activeElement).toBe(dialog.get('#harness-providers').element);
    await click('前往提供商');
    await vi.advanceTimersByTimeAsync(15000);
    expect(calls()).toEqual([{ action: 'check', data: { trigger: 'open' } }]);
    await click('检查更新');
    await flushPromises();
    expect(calls().at(-1)).toEqual({ action: 'check', data: { trigger: 'manual' } });
    await click('重新检测');
    await flushPromises();
    expect(calls()).toHaveLength(2);
  });

  it('KeepAlive 恢复时检查一次，隐藏页面等待展示', async () => {
    const shown = ref(true);
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    const wrapper = defineComponent({
      components: { ProgramVersions },
      setup: () => ({ state, shown }),
      template:
        '<KeepAlive><ProgramVersions v-if="shown" harness="opencode" :state="state" :installing="false" :disabled="false" /></KeepAlive>',
    });
    panel = mount(wrapper);
    await flushPromises();
    expect(calls()).toHaveLength(0);
    visibility.mockReturnValue('visible');
    document.dispatchEvent(new Event('visibilitychange'));
    await flushPromises();
    document.dispatchEvent(new Event('visibilitychange'));
    expect(calls()).toHaveLength(1);
    shown.value = false;
    await flushPromises();
    shown.value = true;
    await flushPromises();
    expect(calls()).toHaveLength(2);
  });

  it('点击才提交目标，不能选择其他版本，检查失败仍显示真实时间', async () => {
    info.check_error = 'VERSION_NETWORK';
    await show();
    expect(panel.text()).toContain('暂时无法检查更新');
    expect(panel.text()).toContain('上次检查');
    expect(panel.text()).toContain('128.0 MiB');
    expect(panel.text()).not.toContain('自动更新');
    expect(panel.findAll('select')).toHaveLength(0);
    expect(calls()).toHaveLength(1);
    await button('更新到推荐版').trigger('click');
    await flushPromises();
    expect(calls().at(-1)).toEqual({ action: 'update', data: { action_id: update } });
    await button('换回上一个版本').trigger('click');
    await flushPromises();
    expect(calls().at(-1)).toEqual({ action: 'rollback', data: { action_id: rollback } });
  });

  it('无法恢复时二次确认，版本变化时作废确认', async () => {
    info.update!.reversible = false;
    await show();
    await button('更新到推荐版').trigger('click');
    expect(panel.text()).toContain('数据可能无法');
    expect(calls()).toHaveLength(1);
    info.update!.action_id = 'b'.repeat(64);
    await panel.setProps({ state: structuredClone(state) });
    await flushPromises();
    expect(panel.text()).not.toContain('确认更新');
    await button('更新到推荐版').trigger('click');
    await button('确认更新').trigger('click');
    expect(calls().at(-1)).toEqual({ action: 'update', data: { action_id: 'b'.repeat(64) } });
  });

  it('明确停用后显示原因，有旧版也不自动切换', async () => {
    info.current.opencode!.revoked = '不支持安全隔离';
    await show();
    expect(panel.text()).toContain('2.5.1 已停用');
    expect(panel.text()).toContain('不支持安全隔离');
    expect(calls()).toHaveLength(1);
    expect(panel.emitted('blocked')?.at(-1)).toEqual([true]);
  });

  it('本机 Codex 配合应用安装的连接组件时，更新入口仅在高级设置', async () => {
    const codex = await server.api.codex({ action: 'status' });
    codex.adapter.source = 'app';
    vi.spyOn(server.api, 'codex').mockResolvedValue(codex);
    info.current = {
      cli: { managed: false, version: '0.178.0', source: 'path', revoked: null },
      adapter: { managed: true, version: '2.14.1', source: 'app', revoked: null },
    };
    info.update!.versions = { adapter: '2.15.0' };
    info.recommended = { adapter: '2.15.0' };
    info.rollback = null;
    panel = mount(CodexConnectionSettings);
    await flushPromises();
    expect(panel.text()).toContain('原渠道更新');
    expect(panel.get('details').text()).toContain('更新到推荐版');
    expect(panel.get('details').text()).toContain('2.15.0');
    expect(panel.get('[data-testid=program-versions]').text()).not.toContain('更新到推荐版');
  });

  it('局域网不读取或展示版本操作', async () => {
    vi.spyOn(navigation, 'localClient').mockReturnValue(false);
    vi.spyOn(server.api, 'opencode').mockResolvedValue({ ...state, local: false });
    panel = mount(OpenCodeSettings);
    await flushPromises();
    expect(panel.text()).not.toContain('检查更新');
    expect(server.api.versions).not.toHaveBeenCalled();
  });

  it('当前任务等待空闲时可以取消，展示每次尝试原因', async () => {
    const job = {
      ...info.installation,
      stage: 'waiting_idle' as const,
      task_id: 'job',
      cancellable: true,
      reason: 'INSTALL_MISSING',
      attempt: 2,
      attempts: [
        { versions: { opencode: '2.6.0' }, error: 'INSTALL_MISSING', total: 1000 },
        { versions: { opencode: '2.5.1' }, error: null, total: 1111 },
      ],
    };
    panel = mount(ProgramProgress, { props: { job, disabled: false, installing: true } });
    expect(panel.text()).toContain('安装包已下架');
    expect(panel.text()).toContain('2.5.1');
    await button('取消等待').trigger('click');
    expect(panel.emitted('cancel')).toEqual([['job']]);
    await panel.setProps({ job: { ...job, stage: 'switching', cancellable: false } });
    expect(panel.text()).not.toContain('取消等待');
  });

  it('程序已生效但刷新失败时，只引导重新检测', () => {
    const job = {
      ...info.installation,
      stage: 'completed' as const,
      error: 'INSTALL_REFRESH',
    };
    panel = mount(ProgramProgress, { props: { job, disabled: false, installing: false } });
    expect(panel.text()).toContain('已生效');
    expect(panel.text()).toContain('重新检测');
    expect(panel.text()).not.toContain('安装失败');
  });
});
