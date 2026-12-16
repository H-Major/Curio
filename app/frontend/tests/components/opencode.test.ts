import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import OpenCodeSettings from '@/components/modals/opencode/OpenCodeSettings.vue';
import ConnectionForm from '@/components/modals/opencode/ConnectionForm.vue';
import ModelCatalog from '@/components/modals/opencode/ModelCatalog.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import ChildBranchDrawer from '@/components/workspace/ChildBranchDrawer.vue';
import { buildMaterialsCacheKey } from '@/lib/attachmentHelpers';
import { sourceKey } from '@/lib/opencode';
import { useBranchStore, useSettingsStore, useUsageStore } from '@/stores';
import type { ModelCapability, QuotaUsage } from '@/types/api';

function button(wrapper: VueWrapper, label: string) {
  const target = wrapper.findAll('button').find((btn) => btn.text() === label);
  if (!target) throw new Error('缺少操作 ' + label);
  return target;
}

describe('OpenCode 连接、问答展示和独立的后台用途', () => {
  let server: MockCurioServer;
  let settings: ReturnType<typeof useSettingsStore>;
  let usage: ReturnType<typeof useUsageStore>;
  const all = () => settings.harness('opencode')!.models;
  const shown = () => settings.modelsFor('opencode').map((m) => m.id);

  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(createPinia());
    server = new MockCurioServer({ persist: false });
    setTransportForTest({ api: server.api, ws: server.ws });
    settings = useSettingsStore();
    usage = useUsageStore();
    await settings.init();
  });

  afterEach(() => {
    server.clearAllTimers();
    vi.useRealTimers();
    setTransportForTest(null);
  });

  async function connect() {
    const state = await server.api.opencode({ action: 'login', data: { kind: 'console' } });
    await settings.refreshCapabilities();
    const q = state.connections[0].quota!;
    const go = all().find((m) => m.source === 'go')!;
    const zen = all().find((m) => m.source === 'zen')!;
    expect(go.native_id).not.toBe(zen.native_id);
    expect(go.id).not.toBe(zen.id);
    expect(go.pool_id).not.toBe(zen.pool_id);
    return { go, zen, q };
  }

  async function choose(model: ModelCapability, visible: ModelCapability[] = []) {
    await settings.patchGlobalSettings({
      harness_preferences: {
        opencode: {
          model: model.id,
          effort: model.supports_effort ? 'default' : null,
          hidden_models: [],
          visible_models: { [model.connection_id!]: visible.map((m) => m.id) },
        },
      },
    });
  }

  it('OC-02 先选择问答默认，后续目录和新连接不会自动挤进问答菜单', async () => {
    expect(settings.availableHarnessIds).not.toContain('opencode');
    const panel = mount(OpenCodeSettings);
    await flushPromises();
    await button(panel, '免费试用').trigger('click');
    await flushPromises();
    expect(all()).toHaveLength(2);
    expect(shown()).toEqual([]);
    const first = all()[0];
    await button(panel, '设为默认').trigger('click');
    await flushPromises();
    expect(settings.defaultsFor('opencode')).toEqual({ model: first.id, effort: null });
    expect(settings.availableHarnessIds).toContain('opencode');
    expect(shown()).toEqual([first.id]);
    const search = panel.get('input[type="search"]');
    await search.setValue('trial-2');
    await button(panel, '展示筛选结果').trigger('click');
    await flushPromises();
    expect(shown()).toHaveLength(2);
    await search.setValue('');
    await button(panel, '隐藏未锁定项').trigger('click');
    await flushPromises();
    expect(shown()).toEqual([first.id]);
    await connect();
    await settings.init();
    expect(all().length).toBeGreaterThan(2);
    expect(shown()).toEqual([first.id]);
    expect(settings.globalSettings.first_use_confirmed).toBe(false);
    panel.unmount();
  });

  it('OC-02 自定义地址更改时清除认证输入，保存只传专用接口', async () => {
    const state = await server.api.opencode({ action: 'status' });
    const form = mount(ConnectionForm, {
      props: {
        account: false,
        state,
        busy: false,
        submit: async (cmd) => {
          await server.api.opencode(cmd);
          return true;
        },
      },
    });
    const search = form.get('input[aria-label="搜索供应商"]');
    await search.setValue('moonshotai-cn');
    expect(form.get('select').text()).toContain('月之暗面');
    expect(form.get('select').text()).toContain('自定义 OpenAI 兼容服务');
    expect(form.get('select').text()).not.toContain('DeepSeek');
    await form.get('select').setValue('custom');
    const url = form.get('input[type="url"]');
    await url.setValue('https://example.com/v1');
    const password = form.get<HTMLInputElement>('input[type="password"]');
    const secret = 'synthetic-only-test';
    await password.setValue(secret);
    await form.get('input[type="checkbox"]').setValue(true);
    await url.setValue('https://gateway.example.com/v1');
    expect(password.element.value).toBe('');
    expect(form.get('button[type="submit"]').attributes('disabled')).toBeDefined();
    await form.get('input[placeholder="服务商提供的模型标识"]').setValue('model');
    await password.setValue(secret);
    await form.get('input[type="checkbox"]').setValue(true);
    await form.get('form').trigger('submit');
    await flushPromises();
    expect(password.element.value).toBe('');
    expect(server.state.opencode?.connections[0].base_url).toBe('https://gateway.example.com/v1');
    expect(
      JSON.stringify([form.emitted('close'), settings.$state, server.state, localStorage]),
    ).not.toContain(secret);
    form.unmount();
  });

  it('OC-05 标题显式选来源、模型、档位后保存，摘要可用隐藏项', async () => {
    const { go, zen } = await connect();
    const trial = all().find((m) => m.source === 'free')!;
    await choose(go, [zen]);
    const form = mount(AuxiliaryModelSettings);
    const harness = form.get('select[aria-label="标题 Harness"]');
    const source = 'select[aria-label="标题来源"]';
    const picker = '[data-testid="model-picker-trigger"]';
    expect(form.find(source).exists()).toBe(false);
    await harness.setValue('opencode');
    expect(form.get(picker).attributes('disabled')).toBeDefined();
    await form.get(source).setValue(sourceKey(zen));
    await form.get(picker).trigger('click');
    expect(form.find('[data-testid="model-option-' + go.id + '"]').exists()).toBe(false);
    await form.get('[data-testid="model-option-' + zen.id + '"]').trigger('click');
    await form.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await form.get('[data-testid="effort-option-high"]').trigger('click');
    expect(settings.globalSettings.title_config).toBeFalsy();
    await button(form, '保存标题辅助').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toEqual({
      harness_id: 'opencode',
      model: zen.id,
      effort: 'high',
      connection_id: zen.connection_id,
      source: 'zen',
    });
    await expect(choose(go, [go])).rejects.toMatchObject({ code: 'MODEL_VISIBILITY_CONFLICT' });
    await harness.setValue('codex');
    expect(form.find(source).exists()).toBe(false);
    await harness.setValue('opencode');
    expect(form.get<HTMLSelectElement>(source).element.value).toBe('');
    const summary = mount(BranchSummarySettings);
    await summary.get('[aria-label="摘要 Harness"]').setValue('opencode');
    await summary.get('[aria-label="分支摘要模型"]').setValue(trial.id);
    await flushPromises();
    expect(settings.globalSettings.branch_summary?.model).toBe(trial.id);
    expect(shown()).not.toContain(trial.id);
    await button(form, '清空').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toBeNull();
    expect(settings.globalSettings.branch_summary?.model).toBe(trial.id);
    form.unmount();
    summary.unmount();
  });

  it('OC-03 Go 比较三个原始窗口，切池时忽略迟到值，Codex 无月额度', async () => {
    const { go, zen, q } = await connect();
    const bar = mount(UsageBar, {
      props: { harnessId: 'opencode', branchId: 'new-node', modelId: go.id, mode: 'expanded' },
    });
    let seq = 0;
    async function update(data: Partial<QuotaUsage>) {
      usage.applyQuota({ ...q, ...data, seq: ++seq });
      await flushPromises();
    }
    await update({});
    expect(bar.text()).toContain('月额度最低');
    expect(bar.text()).toContain('18%');
    await bar.setProps({ mode: 'collapsed' });
    expect(bar.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('18');
    await bar.setProps({ mode: 'expanded' });
    await update({ five_hour_percent: 41.6, week_percent: 41.5, monthly_percent: 41.5 });
    expect(bar.text()).toContain('周额度最低');
    await update({ five_hour_percent: 0, week_percent: 0, monthly_percent: 0 });
    expect(bar.text()).toContain('5 小时额度最低');
    expect(bar.text()).toContain('0%');
    await update({ five_hour_percent: null, week_percent: null, monthly_percent: null });
    expect(bar.text()).toContain('暂不可用');
    await bar.setProps({ modelId: zen.id });
    await update({ monthly_percent: 0 });
    expect(bar.find('[role="progressbar"]').exists()).toBe(false);
    await bar.setProps({ harnessId: 'codex', branchId: null, modelId: null });
    usage.quota = { ...q, pool_id: 'codex:primary' };
    await flushPromises();
    expect(bar.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('42');
    bar.unmount();
  });

  it('OC-03 无推送时每个窗口仍单独过期，忽略未支持的窗口', async () => {
    const { go, q } = await connect();
    vi.useFakeTimers();
    usage.applyQuota({
      ...q,
      supported_usage_fields: { context: true, five_hour: true, week: false, monthly: true },
      week_percent: 0,
      resets_at: { monthly: Date.now() + 1000 },
      expires_at: { five_hour: Date.now() + 2000 },
    });
    const bar = mount(UsageBar, {
      props: { harnessId: 'opencode', modelId: go.id, mode: 'expanded' },
    });
    expect(bar.text()).toContain('月额度最低');
    await vi.advanceTimersByTimeAsync(1000);
    expect(bar.text()).toContain('5 小时额度最低');
    await vi.advanceTimersByTimeAsync(1000);
    expect(bar.text()).toContain('暂不可用');
    bar.unmount();
  });

  it('OC-05 断开筛选中的来源后仍能看到其余模型', async () => {
    const { go } = await connect();
    const state = await server.api.opencode({ action: 'connect', data: { kind: 'free' } });
    await settings.refreshCapabilities();
    const catalog = mount(ModelCatalog, {
      props: { connections: state.connections, disabled: false },
    });
    const filter = 'select[aria-label="筛选来源"]';
    await catalog.get(filter).setValue('go');
    expect(catalog.text()).toContain('opencode-go/');
    const left = await server.api.opencode({ action: 'disconnect', id: go.connection_id! });
    await settings.refreshCapabilities();
    await catalog.setProps({ connections: left.connections });
    expect(catalog.find(filter).exists()).toBe(false);
    expect(catalog.text()).toContain('trial-2');
    catalog.unmount();
  });

  it('OC-04 有继承附件时在发送前提示，改回原服务保留问题和重点', async () => {
    const { go } = await connect();
    await choose(go);
    const branches = useBranchStore();
    const draft = branches.childDrawer;
    Object.assign(draft, {
      open: true,
      harnessId: settings.activeHarnessId,
      question: '分析文件',
      parentBranchId: 'parent',
      focusAttachmentIds: ['item'],
      anchor: {
        message_version_id: 'answer',
        start_offset: 0,
        end_offset: 2,
        exact_text: '文件',
        prefix: '',
        suffix: '',
        normalization_version: 1,
      },
    });
    const key = buildMaterialsCacheKey('parent', { fork_version_id: 'answer' });
    branches.materialsByKey[key] = {
      branch_id: 'parent',
      tip_version_id: 'answer',
      available_count: 1,
      items: [
        {
          origin: 'inherited',
          source_branch_id: 'parent',
          source_question_message_id: 'question',
          source_question_version_id: 'version',
          attachment_id: 'item',
          name: 'note.txt',
          extension: 'txt',
          media_type: 'text/plain',
          size_bytes: 1,
          availability: 'available',
          preview_kind: 'text',
        },
      ],
    };
    const panel = mount(ChildBranchDrawer, { global: { stubs: { teleport: true } } });
    try {
      branches.setChildDrawerHarness('opencode');
      await flushPromises();
      const submit = '[data-testid="child-popover-submit"]';
      expect(panel.get(submit).attributes('disabled')).toBeDefined();
      expect(panel.text()).toContain('OpenCode 当前只支持文本');
      branches.setChildDrawerHarness(settings.activeHarnessId);
      await flushPromises();
      expect(panel.text()).not.toContain('OpenCode 当前只支持文本');
      expect(branches.childDrawer.question).toBe('分析文件');
      expect(branches.childDrawer.focusAttachmentIds).toEqual(['item']);
      expect(branches.materialsByKey[key].items[0].name).toBe('note.txt');
    } finally {
      branches.closeChildDrawer();
      panel.unmount();
    }
  });

  it('OC-04 问答菜单展示同名模型的原始 ID、费用及历史范围', async () => {
    const { go, zen } = await connect();
    await choose(go, [zen]);
    const menu = mount(ModelEffortPicker, {
      props: { harnessId: 'opencode', model: go.id, effort: 'default' },
    });
    await menu.get('[data-testid="model-picker-trigger"]').trigger('click');
    for (const text of [
      '模拟工作区',
      'opencode-go/kimi-k3',
      'opencode/kimi-k3',
      '工作区余额',
      '历史',
    ]) {
      expect(menu.text()).toContain(text);
    }
    menu.unmount();
  });
});
