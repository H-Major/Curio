import { flushPromises, mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { button, legacyHarness } from '../legacyHarness';
import AntigravitySettings from '@/components/modals/antigravity/AntigravitySettings.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';

const fixture = legacyHarness('antigravity', AntigravitySettings);

it('Google 预览、取消、确认，添加密钥后不回显、不存入浏览器', async () => {
  const { server, settings, all } = fixture();
  const panel = mount(AntigravitySettings);
  try {
    await flushPromises();
    await button(panel, '使用已有程序').trigger('click');
    await flushPromises();
    expect(panel.text()).not.toContain('免密码');
    for (const confirm of [false, true]) {
      await button(panel, '添加连接').trigger('click');
      await panel.get('input[aria-label="Antigravity 连接名称"]').setValue('个人');
      await button(panel, 'Google 账号').trigger('click');
      await flushPromises();
      expect(panel.text()).toContain('d***o@example.test');
      expect(all()).toHaveLength(0);
      if (confirm) await panel.get('form').trigger('submit');
      else await button(panel, '取消').trigger('click');
      await flushPromises();
    }
    expect(all()).toHaveLength(2);
    expect(all()[0].billing).toBe('account');
    await button(panel, '添加连接').trigger('click');
    await panel.get('input[aria-label="Antigravity 连接名称"]').setValue('工作');
    await button(panel, 'Gemini API Key').trigger('click');
    expect(panel.text()).toContain('保存后不再显示');
    const secret = panel.get<HTMLInputElement>('input[type="password"]');
    await secret.setValue('mock-only-value');
    await panel.get('form').trigger('submit');
    await flushPromises();
    expect(secret.element.value).toBe('');
    expect(all()).toHaveLength(4);
    expect(all()[2].billing).toBe('paid');
    expect(all()[2].id).not.toBe(all()[0].id);
    expect(all()[2].native_id).toBe(all()[0].native_id);
    expect(JSON.stringify([settings.$state, localStorage, server.state])).not.toContain(
      'mock-only-value',
    );
    expect(panel.text()).not.toContain('mock-only-value');
  } finally {
    panel.unmount();
  }
});

it('同名模型可分别作为标题和摘要，保存档位和清空互不影响', async () => {
  const { server, settings, connect, all } = fixture();
  await connect();
  const { candidate } = await server.api.previewGoogle();
  await server.api.antigravity({
    action: 'login/reuse',
    data: { token: candidate!.token, alias: '个人' },
  });
  await settings.refreshCapabilities();
  const [paid, fixed, personal] = all();
  expect(paid.native_id).toBe(personal.native_id);
  const title = mount(AuxiliaryModelSettings);
  const summary = mount(BranchSummarySettings);
  try {
    await title.get('[aria-label="自动起标题 Harness"]').setValue('antigravity');
    expect(title.find('[aria-label="自动起标题服务商"]').exists()).toBe(false);
    await title.get('[data-testid="model-picker-trigger"]').trigger('click');
    await title.get('[data-testid="model-option-' + personal.id + '"]').trigger('click');
    await title.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await title.get('[data-testid="effort-option-high"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toEqual({
      harness_id: 'antigravity',
      model: personal.id,
      effort: 'high',
    });
    await summary.get('[aria-label="长对话自动总结 Harness"]').setValue('antigravity');
    await summary.get('[data-testid="model-picker-trigger"]').trigger('click');
    await summary.get('[data-testid="model-option-' + paid.id + '"]').trigger('click');
    await summary.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await summary.get('[data-testid="effort-option-low"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toEqual({
      harness_id: 'antigravity',
      model: paid.id,
      effort: 'low',
    });
    await button(title, '清空').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toBeFalsy();
    expect(settings.globalSettings.branch_summary?.model).toBe(paid.id);
    await summary.get('[data-testid="model-picker-trigger"]').trigger('click');
    await summary.get('[data-testid="model-option-' + fixed.id + '"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary?.model).toBe(fixed.id);
    expect(settings.globalSettings.branch_summary?.effort).toBeFalsy();
    await button(summary, '清空').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toBeFalsy();
  } finally {
    title.unmount();
    summary.unmount();
  }
});

it('未发布推荐包的平台保留官方安装指引与指定路径，不显示不可用的安装线路', async () => {
  const { server } = fixture();
  const state = await server.api.antigravity({ action: 'status' });
  state.candidates = [];
  state.private_login = false;
  state.versions.recommended = {};
  state.versions.unavailable = 'VERSION_UNSUPPORTED';
  vi.spyOn(server.api, 'antigravity').mockResolvedValue(state);
  const panel = mount(AntigravitySettings);
  try {
    await flushPromises();
    expect(panel.text()).toContain('当前系统暂不支持一键安装');
    expect(panel.text()).toContain('指定程序');
    expect(panel.text()).not.toContain('一键安装 Antigravity');
    expect(panel.text()).not.toContain('国内优先');
    expect(panel.get('a').attributes('href')).toMatch(/^https:\/\/antigravity\.google\//);
  } finally {
    panel.unmount();
  }
});

it('只有部分下载才提示继续安装，完整缓存和首次下载显示一键安装', async () => {
  const { server } = fixture();
  const state = await server.api.antigravity({ action: 'status' });
  state.candidates = [];
  vi.spyOn(server.api, 'antigravity').mockResolvedValue(state);
  for (const downloaded of [0, 20, 100]) {
    state.versions.installation.downloaded = downloaded;
    state.versions.installation.total = 100;
    const panel = mount(AntigravitySettings);
    try {
      await flushPromises();
      const label = downloaded === 20 ? '继续安装 Antigravity' : '一键安装 Antigravity';
      expect(button(panel, label).attributes('disabled')).toBeUndefined();
      expect(panel.find('[aria-label="Antigravity 下载线路"]').exists()).toBe(false);
    } finally {
      panel.unmount();
    }
  }
});
