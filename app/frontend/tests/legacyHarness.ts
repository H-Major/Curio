import type { Component } from 'vue';
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import Composer from '@/components/workspace/Composer.vue';
import { useBranchStore, useSettingsStore, useTreeStore } from '@/stores';

export function button(panel: VueWrapper, label: string) {
  const target = panel.findAll('button').find((b) => b.text() === label);
  if (!target) throw new Error('缺少操作 ' + label);
  return target;
}

// Shared cases for the two single-user Mock panels. Account plugins use harnessContract.
export function legacyHarness(id: 'antigravity' | 'dsh', Panel: Component) {
  let server: MockCurioServer;
  let settings: ReturnType<typeof useSettingsStore>;
  const all = () => settings.harness(id)!.models;
  const shown = () => settings.modelsFor(id);
  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(createPinia());
    server = new MockCurioServer({ persist: false });
    setTransportForTest(server);
    settings = useSettingsStore();
    await settings.init();
  });
  afterEach(() => {
    server.clearAllTimers();
    useBranchStore().resetAll();
    setTransportForTest(null);
    vi.restoreAllMocks();
  });
  async function connect() {
    const data = { alias: '工作', key: 'example-only' };
    if (id === 'dsh') {
      await server.api.dsh({ action: 'program', data: { path: '/mock/bin/dsh' } });
      await server.api.dsh({ action: 'connections', data: { ...data, kind: 'api_key' } });
    } else {
      await server.api.antigravity({ action: 'program', data: { path: '/mock/bin/agy' } });
      await server.api.antigravity({ action: 'connections', data });
    }
    await settings.refreshCapabilities();
  }

  it(id + ' 切换模型时保留草稿，按能力确认强度后发送原问题', async () => {
    await connect();
    const model = all()[0].id;
    const trees = useTreeStore();
    const branches = useBranchStore();
    await trees.fetchTrees();
    const branchId = (await trees.openSession('default', 'codex')).root_branch.id;
    await branches.loadBranch(branchId);
    const composer = mount(Composer, { props: { branchId } });
    try {
      await composer.get('textarea').setValue('这是我的第一问');
      await composer.get('[data-testid="composer-toggle"]').trigger('click');
      await composer.get('[data-testid="harness-picker-trigger"]').trigger('click');
      await composer.get('[data-testid="harness-option-' + id + '"]').trigger('click');
      await flushPromises();
      await composer.get('[data-testid="model-picker-trigger"]').trigger('click');
      await composer.get('[data-testid="model-option-' + model + '"]').trigger('click');
      if (id === 'antigravity') {
        expect(
          composer.get('[data-testid="composer-send-button"]').attributes('disabled'),
        ).toBeDefined();
        await composer.get('[data-testid="effort-picker-trigger"]').trigger('click');
        await composer.get('[data-testid="effort-option-low"]').trigger('click');
        expect(composer.text()).toContain('附件读取和联网搜索暂不可用');
      }
      await flushPromises();
      const effort = id === 'antigravity' ? 'low' : null;
      expect(branches.combo(branchId)).toMatchObject({ harnessId: id, model, effort });
      expect(settings.globalSettings.first_use_confirmed).toBe(false);
      expect(branches.getDraft(branchId)).toBe('这是我的第一问');
      const send = vi.spyOn(server.api, 'submitQuestion');
      await branches.submitQuestion(branchId);
      expect(send).toHaveBeenCalledWith(
        branchId,
        expect.objectContaining({ harness_id: id, model, effort }),
        expect.any(String),
      );
    } finally {
      composer.unmount();
    }
  });

  it(id + ' 模型可见性与默认值一致，仅确认后发起验证', async () => {
    await connect();
    const verify = vi.spyOn(server.api, id === 'dsh' ? 'verifyDsh' : 'verifyAntigravity');
    const panel = mount(Panel, { attachTo: document.body });
    try {
      await flushPromises();
      expect(shown()).toHaveLength(2);
      const [first] = all();
      const checkbox = () =>
        panel.get<HTMLInputElement>(`input[aria-label="展示 ${first.label}"]`).element;
      async function hideFirst() {
        const input = checkbox();
        expect(input.checked).toBe(true);
        expect(input.disabled).toBe(false);
        input.click();
        await flushPromises();
      }
      await hideFirst();
      expect(shown().map((m) => m.id)).not.toContain(first.id);
      for (const component of [BranchSummarySettings, AuxiliaryModelSettings]) {
        const p = mount(component);
        await p.get('select').setValue(id);
        expect(p.text()).not.toContain(first.label);
        p.unmount();
      }
      await button(panel, '设为默认').trigger('click');
      if (id === 'antigravity') {
        await panel.get('select[aria-label="默认思考强度"]').setValue('high');
        await button(panel, '确认默认组合').trigger('click');
      }
      await flushPromises();
      expect(shown()).toHaveLength(2);
      expect(settings.defaultsFor(id)).toEqual({
        model: first.id,
        effort: id === 'antigravity' ? 'high' : null,
      });
      await button(panel, id === 'dsh' ? '验证模型' : '验证工具').trigger('click');
      expect(verify).not.toHaveBeenCalled();
      await button(panel, '确认发送一次').trigger('click');
      await flushPromises();
      expect(verify).toHaveBeenCalledOnce();
      expect(all().map((m) => m.search_available)).toEqual([true, false]);
      await hideFirst();
      expect(shown()).toHaveLength(2);
      expect(checkbox().checked).toBe(true);
    } finally {
      panel.unmount();
    }
  });

  return () => ({ server, settings, connect, all, shown });
}
