import { useTimelineStore } from '@/stores/timeline';
import { useProjectStore } from '@/stores/project';
import { mobileViewport } from '../mobileViewport';
import { workspacePinia } from '../workspaceAccount';
import { deferred } from '../workspaceFixture';
import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { useAuthStore } from '@/stores/auth';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { DEFAULT_ERROR_MESSAGES, responseError } from '@/api/errors';
import { setTransportForTest } from '@/api/transport';
import AttachmentChip from '@/components/attachments/AttachmentChip.vue';
import ModelPages from '@/components/workspace/ModelPages.vue';
import Composer from '@/components/workspace/Composer.vue';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import QuestionQueue from '@/components/workspace/QuestionQueue.vue';
import {
  useBranchStore,
  useRunStore,
  useSettingsStore,
  useTreeStore,
  useUsageStore,
} from '@/stores';

const branchId = 'b-ast';
const send = '[data-testid="composer-send-button"]';
const stop = '[data-testid="composer-stop-button"]';
const toggle = '[data-testid="composer-toggle"]';
let mock: MockCurioServer;

async function typeQuestion(input: HTMLTextAreaElement, value: string) {
  expect(input.disabled).toBe(false);
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await flushPromises();
}

enableAutoUnmount(afterEach);
beforeEach(async () => {
  localStorage.clear();
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false, chunkIntervalMs: 100 });
  setTransportForTest(mock);
  await useSettingsStore().init();
  await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
  const store = useBranchStore();
  const runs = useRunStore();
  await useTreeStore().loadTree('tree-recursion');
  runs.setBranchRefreshHook((id, request) => store.refreshBranchIfLoaded(id, request));
  runs.initWs();
  await store.loadBranch(branchId);
  await flushPromises();
});

afterEach(() => {
  useRunStore().disposeWs();
  useBranchStore().resetAll();
  mock.clearAllTimers();
  setTransportForTest(null);
  vi.useRealTimers();
});

function open() {
  return mount(Composer, { props: { branchId }, attachTo: document.body });
}

it('AC-09c 模型分页遇到临时超时后保留原列表并接着读取', async () => {
  const settings = useSettingsStore();
  const target = settings.registered.get('codex')!;
  const first = target.models[0];
  target.catalog = { ...target.catalog!, next_cursor: 'more', complete: false };
  const query = vi.spyOn(mock.api, 'queryModels')
    .mockRejectedValueOnce(responseError(504))
    .mockResolvedValueOnce({
      models: [{ ...first, id: 'later' }],
      catalog: { ...target.catalog, next_cursor: null, complete: true },
    });
  const view = mount(ModelPages, { props: { harnessId: 'codex' } });
  await view.get('button').trigger('click');
  await flushPromises();
  expect(view.find('[role=status]').exists()).toBe(true);
  expect(view.text()).not.toContain('读取失败');
  await vi.waitFor(() => expect(target.models.some((m) => m.id === 'later')).toBe(true));
  expect(target.models[0].id).toBe(first.id);
  expect(query).toHaveBeenCalledTimes(2);
});

it('AC-26 旧连接失效，按原强度切换另一连接的同一模型，不改草稿或发送', async () => {
  const settings = useSettingsStore();
  const branches = useBranchStore();
  const caps = mock.state.capabilities;
  const row = { ...caps.models[0], native_id: 'family/v1' };
  const target = (id: string) => ({ ...row, id, connection_id: id, connection_label: id });
  caps.models = [
    { ...target('旧连接'), available: false },
    { ...target('同名'), native_id: 'family/V1' },
    { ...target('缺档'), supports_effort: false, efforts: [] },
    { ...target('待核实'), catalog_status: 'unconfirmed' },
    target('隐藏'),
    target('连接甲'),
    target('连接乙'),
  ];
  Object.assign(branches.branchesById[branchId], { next_model: '旧连接', next_effort: 'high' });
  settings.accountSettings!.harness_preferences.codex.hidden_models = ['隐藏'];
  await settings.refreshCapabilities();
  const save = vi.spyOn(mock.api, 'savePreference');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const view = open();
  await view.get('textarea').setValue('继续之前的问题');
  await flushPromises();
  expect(view.find('[role="alert"]').exists()).toBe(false);
  await view.get(send).trigger('click');
  await flushPromises();
  const alert = view.get('[role="alert"]');
  expect(alert.text()).not.toContain('被拒绝');
  const options = alert.findAll('button').filter((button) => button.text().includes(row.label));
  expect(options).toHaveLength(2);
  expect(options[0].text()).toContain('连接甲');
  expect(options[1].text()).toContain('连接乙');
  expect(save).not.toHaveBeenCalled();
  save.mockRejectedValueOnce(new Error('保存失败'));
  await options[1].trigger('click');
  await flushPromises();
  expect(branches.combo(branchId).model).toBe('旧连接');
  await options[1].trigger('click');
  await flushPromises();
  expect(branches.combo(branchId)).toEqual({ harnessId: 'codex', model: '连接乙', effort: 'high' });
  expect(view.find('[role="alert"]').exists()).toBe(false);
  expect(view.get('textarea').element.value).toBe('继续之前的问题');
  expect(submit).toHaveBeenCalledOnce();
});

it('AC-26 换对话后丢弃旧连接的迟到候选，不串用错误提示', async () => {
  const branches = useBranchStore();
  await branches.loadBranch('b-root');
  branches.branchesById[branchId].next_model = 'gone';
  const pending = deferred<void>();
  const query = vi.spyOn(mock.api, 'queryModels').mockImplementationOnce(async () => {
    await pending.promise;
    return {
      catalog: useSettingsStore().harness('codex')!.catalog!,
      models: [
        {
          ...useSettingsStore().registered.get('codex')!.models[0],
          id: 'late',
          connection_id: 'late',
        },
      ],
    };
  });
  const view = open();
  branches.modelRecoveryBanner = {
    branchId, code: 'MODEL_UNAVAILABLE', message: '旧模型无法使用', source: 'composer',
  };
  await flushPromises();
  expect(query).toHaveBeenCalledWith('codex', expect.objectContaining({ recover: 'gone' }));
  expect(view.text()).not.toContain('请调整强度');
  const check = deferred<void>();
  vi.spyOn(useSettingsStore(), 'recheckConnection').mockReturnValueOnce(check.promise);
  await view
    .get('[role="alert"]')
    .findAll('button')
    .find((button) => button.text() === '检查连接')!
    .trigger('click');
  await view.setProps({ branchId: 'b-root' });
  branches.modelRecoveryBanner = {
    branchId: 'b-root', code: 'UNSUPPORTED_EFFORT', message: '请调整强度', source: 'composer',
  };
  check.resolve();
  pending.resolve();
  await flushPromises();
  expect(view.text()).toContain('请调整强度');
  expect(
    useSettingsStore()
      .modelsFor('codex')
      .some((m) => m.id === 'late'),
  ).toBe(false);
});

it('AC-26 后台超时不预警，发送失败才可复检，恢复时保留草稿且不重发', async () => {
  const settings = useSettingsStore();
  const branches = useBranchStore();
  const row = mock.state.capabilities.models[0];
  Object.assign(row, {
    connection_id: 'original',
    catalog_state: 'stale',
    catalog_error: 'CONNECTION_CATALOG_TIMEOUT',
  });
  Object.assign(branches.branchesById[branchId], { next_model: row.id, next_effort: null });
  await settings.refreshCapabilities();
  const submit = vi.spyOn(mock.api, 'submitQuestion')
    .mockRejectedValueOnce(responseError(409, { code: 'CATALOG_UNAVAILABLE' }));
  const view = open();
  await view.get('textarea').setValue('保留问题');
  await flushPromises();
  const check = () =>
    view.get('[role="alert"]').findAll('button').find((b) => b.text() === '检查连接')!;
  expect(view.find('[role="alert"]').exists()).toBe(false);
  const query = mock.api.queryModels;
  const prepare = vi.fn();
  const pending = deferred<void>();
  vi.spyOn(mock.api, 'queryModels').mockImplementation(async (id, body) => {
    if (body.prepare) {
      prepare(id, body);
      if (prepare.mock.calls.length === 1) {
        row.catalog_error = 'CONNECTION_CATALOG_TIMEOUT';
        throw responseError(503, { code: row.catalog_error });
      }
      await pending.promise;
      row.catalog_state = 'ready';
      delete row.catalog_error;
    }
    return query(id, body);
  });
  await view.get(send).trigger('click');
  await flushPromises();
  expect(submit).toHaveBeenCalledTimes(1);
  expect(prepare).not.toHaveBeenCalled();
  expect(view.get('[role="alert"]').text()).toContain(DEFAULT_ERROR_MESSAGES.CATALOG_UNAVAILABLE);
  await check().trigger('click');
  await flushPromises();
  expect(prepare).toHaveBeenCalledWith('codex', { ids: [row.id], prepare: true });
  expect(check().exists()).toBe(true);
  await check().trigger('click');
  expect(view.get('textarea').element.disabled).toBe(false);
  pending.resolve();
  await flushPromises();
  expect(prepare).toHaveBeenCalledTimes(2);
  expect(view.find('[role="alert"]').exists()).toBe(false);
  expect(branches.combo(branchId).model).toBe(row.id);
  expect(view.get('textarea').element.value).toBe('保留问题');
  expect(submit).toHaveBeenCalledTimes(1);
  await view.get('textarea').setValue('保留问题，修改后发送');
  await view.get(send).trigger('click');
  await vi.waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
  expect(submit.mock.calls[1][1]).toMatchObject({ question: '保留问题，修改后发送', model: row.id });
});

it('AC-26 提交失败后可切换，固定强度只接受原来的默认档', async () => {
  const settings = useSettingsStore();
  const branches = useBranchStore();
  const row = { ...mock.state.capabilities.models[0], native_id: 'family/v1' };
  mock.state.capabilities.models = [
    { ...row, connection_id: 'old', catalog_state: 'stale' },
    {
      ...row,
      id: 'fixed',
      connection_id: 'new',
      connection_label: '备用',
      supports_effort: false,
      efforts: [],
    },
  ];
  const branch = branches.branchesById[branchId];
  Object.assign(branch, { next_model: row.id, next_effort: 'high' });
  await settings.refreshCapabilities();
  const view = open();
  await flushPromises();
  expect(view.find('[role="alert"]').exists()).toBe(false);
  branches.modelRecoveryBanner = {
    branchId,
    code: 'MODEL_UNAVAILABLE',
    message: '模型不可用',
    source: 'composer',
  };
  await flushPromises();
  const alert = view.get('[role="alert"]');
  expect(alert.text()).not.toContain('备用');
  branch.next_effort = null;
  await flushPromises();
  await alert
    .findAll('button')
    .find((button) => button.text().includes('备用'))!
    .trigger('click');
  await flushPromises();
  expect(branches.combo(branchId)).toMatchObject({ model: 'fixed', effort: null });
});

it('桌面加号菜单提供文件、会话与用量圆环，保留原布局、多行选区和真实余量', async () => {
  mock.state.question_files_by_qv = {};
  await useBranchStore().loadBranchAttachments(branchId);
  const view = open();
  const input = view.get('textarea');
  const button = view.get(toggle);
  const body = new DOMWrapper(document.body);
  const panel = '[data-testid="composer-tools"]';
  const picker = vi.spyOn(view.get<HTMLInputElement>('[data-testid="composer-file-input"]').element, 'click');
  input.element.focus();
  await input.setValue('一行');
  await button.trigger('click');
  await flushPromises();
  expect(view.get('.composer-layout').classes()).not.toContain('stacked');
  const menu = body.get(panel);
  expect(menu.find('[data-testid="composer-materials-trigger"]').exists()).toBe(false);
  expect(menu.find('[data-field="harness"]').exists()).toBe(false);
  expect(menu.find('[data-field="model"]').exists()).toBe(false);
  expect(menu.find('input[type="range"]').exists()).toBe(false);
  expect(menu.text()).toContain('上下文');
  expect(menu.text()).toContain('额度余量');
  expect(menu.text()).toContain('42%');
  expect(menu.get('svg[role="progressbar"]').attributes('aria-valuenow')).toBe('42');
  await menu.get('[data-testid="composer-attach-button"]').trigger('click');
  expect(picker).toHaveBeenCalledOnce();
  expect(button.attributes('aria-expanded')).toBe('false');

  await input.setValue('第一行\n第二行');
  input.element.setSelectionRange(1, 5);
  await button.trigger('click');
  await flushPromises();
  expect(view.get('.composer-layout').classes()).toContain('stacked');
  await body.get(panel).trigger('keydown', { key: 'Escape' });
  expect(button.attributes('aria-expanded')).toBe('false');
  expect(view.get('textarea').element).toBe(input.element);
  expect([input.element.selectionStart, input.element.selectionEnd]).toEqual([1, 5]);
});

it('IN-05 加号菜单无可用额度信息时隐藏额度余量行，有真实 0% 时保留', async () => {
  const usage = useUsageStore();
  const poolId = mock.state.quota.pool_id;
  usage.applyQuota({
    pool_id: poolId,
    seq: 100,
    supported_usage_fields: { context: true, five_hour: false, week: false },
    five_hour_percent: null,
    week_percent: null,
  });
  const view = open();
  await view.get(toggle).trigger('click');
  await flushPromises();
  const menu = new DOMWrapper(document.body).get('[data-testid="composer-tools"]');
  expect(menu.text()).toContain('上下文');
  expect(menu.text()).not.toContain('额度余量');

  usage.applyQuota({
    pool_id: poolId,
    seq: 101,
    supported_usage_fields: { context: true, five_hour: true, week: true },
    five_hour_percent: 0,
    week_percent: null,
  });
  await flushPromises();
  expect(menu.text()).toContain('额度余量');
  expect(menu.text()).toContain('0%');

  usage.applyQuota({
    pool_id: poolId,
    seq: 102,
    supported_usage_fields: { context: true, five_hour: true, week: true },
    five_hour_percent: 0,
    week_percent: null,
    resets_at: { five_hour: Date.now() - 1000 },
  });
  await flushPromises();
  expect(menu.text()).not.toContain('额度余量');
});

it('输入法选词、按键连发和提交中的连击均不误发，失败后保留草稿', async () => {
  const view = open();
  const input = view.get('textarea');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  await input.setValue('[超限] 原稿');
  await input.trigger('keydown', { key: 'Enter', isComposing: true });
  await input.trigger('keydown', { key: 'Enter', keyCode: 229 });
  await input.trigger('keydown', { key: 'Enter', repeat: true });
  await input.trigger('keydown', { key: 'Enter', shiftKey: true });
  expect(view.emitted('submitting')).toBeUndefined();
  await Promise.all([view.get(send).trigger('click'), view.get(send).trigger('click')]);
  await flushPromises();
  expect(submit).toHaveBeenCalledTimes(1);
  expect(input.element.value).toBe('[超限] 原稿');
  expect(view.get(send).attributes('disabled')).toBeUndefined();
});

it('恢复前台时首击即可打开 Harness，身份复核后原菜单可操作', async () => {
  const view = open();
  const auth = useAuthStore();
  auth.masked = true;
  await flushPromises();
  await view.get('[data-testid="composer-harness"]').trigger('click');
  await flushPromises();
  const picker = new DOMWrapper(document.body).get('[data-testid="harness-picker-trigger"]');
  expect(picker.attributes('disabled')).toBeDefined();
  auth.masked = false;
  await flushPromises();
  expect(picker.element.isConnected).toBe(true);
  expect(picker.attributes('disabled')).toBeUndefined();
});

it('手机选完模型后触碰输入框立即收起提问选项，保留焦点和草稿', async () => {
  mobileViewport(390);
  try {
    const view = open();
    const input = view.get('textarea');
    await input.setValue('草稿');
    const trigger = view.get('[data-testid="composer-harness"]');
    await trigger.trigger('click');
    await flushPromises();
    const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
    const picker = menu.get('[data-testid="model-picker-trigger"]');
    await picker.trigger('pointerdown', { pointerType: 'touch' });
    await picker.trigger('click');
    await menu.get('[data-testid="model-option-codex-mini-fast"]').trigger('click');
    await flushPromises();
    expect(trigger.attributes('aria-expanded')).toBe('true');

    await input.trigger('pointerdown', { pointerType: 'touch' });
    expect(trigger.attributes('aria-expanded')).toBe('false');
    input.element.focus();
    await flushPromises();
    expect(document.activeElement).toBe(input.element);
    expect(input.element.value).toBe('草稿');
    expect(useBranchStore().combo(branchId).model).toBe('codex-mini-fast');
  } finally {
    vi.unstubAllGlobals();
  }
});

it('生成时可为下一问改选模型，保留草稿与本轮模型', async () => {
  vi.useFakeTimers();
  const view = open();
  const input = view.get('textarea');
  await input.setValue('第一问');
  await view.get(send).trigger('click');
  await flushPromises();
  const runs = useRunStore();
  const { run_id, model, effort } = runs.getActiveRunForBranch(branchId)!;
  await input.setValue('下一问');
  await view.get('[data-testid="composer-harness"]').trigger('click');
  await flushPromises();
  const menu = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
  await menu.get('[data-testid="model-picker-trigger"]').trigger('click');
  await menu.get('[data-testid="model-option-codex-mini-fast"]').trigger('click');
  await flushPromises();
  expect(useBranchStore().combo(branchId).model).toBe('codex-mini-fast');
  expect(model).not.toBe('codex-mini-fast');
  expect(runs.getActiveRunForBranch(branchId)).toMatchObject({ run_id, model, effort });
  expect(useSettingsStore().accountSettings?.harness_preferences.codex.default?.model).toBe('codex-mini-fast');
  expect(input.element.value).toBe('下一问');
});

it.each(['completed', 'failed', 'interrupted'] as const)(
  '预写内容在 %s、刷新和切回后仍在，没有排队或自动发送',
  async (status) => {
    vi.useFakeTimers();
    const store = useBranchStore();
    const runs = useRunStore();
    const view = open();
    const input = view.get('textarea');
    const submit = vi.spyOn(mock.api, 'submitQuestion');
    const cancel = vi.spyOn(mock.api, 'cancelRun');
    await input.setValue(status === 'failed' ? '[失败] 第一问' : '第一问');
    await view.get(toggle).trigger('click');
    await input.trigger('keydown', { key: 'Enter' });
    await flushPromises();
    expect(view.get(toggle).attributes('aria-expanded')).toBe('false');
    expect(view.find(send).exists()).toBe(false);
    expect(input.element.disabled).toBe(false);
    expect(input.element.readOnly).toBe(false);
    expect(input.element.value).toBe('');
    expect(view.find('[data-testid="composer-harness"]').exists()).toBe(true);
    await input.setValue('下一问\n保留这行');
    expect(view.find('[data-testid="composer-quota"]').exists()).toBe(false);
    expect(view.get(send).attributes('aria-label')).toContain('引导');
    useSettingsStore().setSendShortcut('ctrl_enter');
    expect(view.find(stop).exists()).toBe(true);
    expect(cancel).not.toHaveBeenCalled();
    expect(submit).toHaveBeenCalledTimes(1);
    await store.flushQuestionDraftSync(branchId);
    const run = runs.getActiveRunForBranch(branchId)!;
    if (status === 'interrupted') {
      mock.clearAllTimers();
      mock.state.branches[branchId].active_run_id = null;
      mock.state.versions[run.answer_version_id].status = status;
      Object.assign(mock.state.runs[run.run_id], {
        seq: run.seq + 1,
        status,
        visible_status: status,
      });
    }
    mock.simulateDisconnectAndReconnect(25);
    await vi.advanceTimersByTimeAsync(3500);
    expect(runs.runsById[run.run_id].visible_status).toBe(status);
    await view.setProps({ branchId: 'b-root' });
    expect(input.element.value).toBe('');
    await view.setProps({ branchId });
    await store.refreshBranchIfLoaded(branchId);
    await flushPromises();
    expect(input.element.value).toBe('下一问\n保留这行');
    expect(view.get(send).attributes('disabled')).toBeUndefined();
    expect(submit).toHaveBeenCalledTimes(1);
    expect((await mock.api.listBranchDrafts(branchId))[0].question).toBe(input.element.value);
    if (status === 'completed') {
      await input.trigger('keydown', { key: 'Enter' });
      expect(submit).toHaveBeenCalledTimes(1);
      await input.trigger('keydown', { key: 'Enter', metaKey: true });
      await flushPromises();
      expect(submit).toHaveBeenCalledTimes(2);
      expect(submit.mock.calls[1][1].question).toBe('下一问\n保留这行');
    }
  },
);

it('停止仅作用于本轮，等待取消时禁止重复停止和提交', async () => {
  const view = open();
  const input = view.get('textarea');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const actual = mock.api.cancelRun;
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  const cancel = vi.spyOn(mock.api, 'cancelRun').mockImplementationOnce(async (...args) => {
    await pending;
    return actual(...args);
  });
  await typeQuestion(input.element, '第一问');
  view.get<HTMLButtonElement>(send).element.click();
  await flushPromises();
  await typeQuestion(input.element, '下一问');
  expect(useBranchStore().getDraft(branchId)).toBe('下一问');
  view.get<HTMLButtonElement>(stop).element.click();
  const run = useRunStore().getActiveRunForBranch(branchId)!;
  mock.emitRawWsEvent({
    type: 'run.status',
    run_id: run.run_id,
    branch_id: branchId,
    seq: run.seq + 1,
    status: 'cancelling',
    visible_status: 'cancelling',
  });
  await flushPromises();
  expect(view.get(stop).attributes('disabled')).toBeDefined();
  await view.get(stop).trigger('click');
  await input.trigger('keydown', { key: 'Enter' });
  expect(cancel).toHaveBeenCalledTimes(1);
  release();
  await flushPromises();
  expect(input.element.value).toBe('下一问');
  expect(view.get(send).attributes('disabled')).toBeUndefined();
  expect(submit).toHaveBeenCalledTimes(1);
});

it('停止请求失败后核对运行状态，可以再次停止且不丢下一问', async () => {
  const view = open();
  await view.get('textarea').setValue('第一问');
  await view.get(send).trigger('click');
  await flushPromises();
  await view.get('textarea').setValue('下一问');
  // 本轮先核实并自动补停一次。两次回执都丢失且仍在运行才恢复手动停止。
  const cancel = vi.spyOn(mock.api, 'cancelRun')
    .mockRejectedValueOnce(new Error('停止请求失败'))
    .mockRejectedValueOnce(new Error('补停请求失败'));
  await view.get(stop).trigger('click');
  await flushPromises();
  expect(cancel).toHaveBeenCalledTimes(2);
  expect(view.get(stop).attributes('disabled')).toBeUndefined();
  await view.get(stop).trigger('click');
  await flushPromises();
  expect(view.get('textarea').element.value).toBe('下一问');
  expect(view.find(send).exists()).toBe(true);
});

it('草稿同步失败时不发送旧内容，重试保存后仍需手动发送', async () => {
  const view = open();
  const store = useBranchStore();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  await view.get('textarea').setValue('旧内容');
  await store.flushQuestionDraftSync(branchId);
  await view.get('textarea').setValue('新内容');
  vi.spyOn(mock.api, 'patchDraft').mockRejectedValueOnce(new Error('同步失败'));
  await view.get(send).trigger('click');
  await flushPromises();
  expect(view.get('textarea').element.value).toBe('新内容');
  expect(view.get(send).attributes('disabled')).toBeDefined();
  await view
    .findAll('button')
    .find((b) => b.text() === '重试保存')!
    .trigger('click');
  await flushPromises();
  expect(view.get(send).attributes('disabled')).toBeUndefined();
  expect(submit).not.toHaveBeenCalled();
  await view.get(send).trigger('click');
  await flushPromises();
  expect(submit.mock.calls[0][1].question).toBe('新内容');
});

it('附件排队和确认时仅显示文件信息，传输时显示真实进度', async () => {
  const chip = mount(AttachmentChip, {
    props: { mode: 'draft', name: 'notes.md', sizeBytes: 1024, state: 'queued_local' },
  });
  const info = chip.text();
  expect(info).toContain('notes.md');
  expect(info).not.toContain('等待上传');
  await chip.setProps({ state: 'uploading', progress: 37 });
  expect(chip.text()).toContain('37%');
  expect(chip.get('[role=progressbar]').attributes('aria-valuenow')).toBe('37');
  await chip.setProps({ state: 'confirming', progress: 100 });
  expect(chip.text()).toBe(info);
  expect(chip.find('[data-testid="upload-just-completed-tick"]').exists()).toBe(false);
  await chip.setProps({ state: 'ready', justCompleted: true });
  expect(chip.find('[data-testid="upload-just-completed-tick"]').exists()).toBe(true);
  await chip.setProps({ state: 'failed', justCompleted: false });
  expect(chip.find('[role=progressbar]').exists()).toBe(false);
  expect(chip.text()).toContain('上传失败');
});

it('文件选择器允许任意格式，粘贴网页和无后缀文件可上传', async () => {
  const view = open();
  expect(view.get('[data-testid="composer-file-input"]').attributes('accept')).toBeUndefined();
  const files = [new File(['<html>'], 'effort.html'), new File(['note'], 'README')];
  await view.get('textarea').trigger('paste', { clipboardData: { files } });
  await vi.waitFor(() => {
    const { uploads } = useBranchStore().getQuestionDraft(branchId);
    expect(uploads.map((item) => item.attachment?.preview_kind)).toEqual(['none', 'none']);
  });
});

it('收起时粘贴截图和上传失败均保留文字，显示资料与修复入口', async () => {
  const view = open();
  const input = view.get('textarea');
  await input.setValue('读截图');
  mock.failNextUpload('STORAGE_FULL');
  const file = new File(['mock image'], 'image.png', { type: 'image/png' });
  await input.trigger('paste', { clipboardData: { files: [file] } });
  const slot = () => useBranchStore().getQuestionDraft(branchId);
  await vi.waitFor(() => expect(slot().uploads[0]?.state).toBe('failed'));
  expect(view.get(toggle).attributes('aria-expanded')).toBe('false');
  expect(view.find('[data-testid="draft-attachments-bar"]').exists()).toBe(true);
  expect(view.get(send).attributes('disabled')).toBeDefined();
  expect(view.text()).toContain('重试或移除');
  await useBranchStore().retryQuestionUpload(branchId, slot().uploads[0].uploadId);
  await vi.waitFor(() => expect(slot().uploads[0]?.state).toBe('ready'));
  expect(input.element.value).toBe('读截图');
  expect(view.get(send).attributes('disabled')).toBeUndefined();
});

it('忽略受理前的旧草稿快照和预写保存前的空列表', async () => {
  const store = useBranchStore();
  const load = mock.api.listBranchDrafts;
  store.setDraft(branchId, '第一问');
  await store.flushQuestionDraftSync(branchId);
  const old = await load(branchId);
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  const list = vi.spyOn(mock.api, 'listBranchDrafts');
  list.mockImplementationOnce(async () => {
    await pending;
    return old;
  });
  const stale = store.loadBranchDrafts(branchId);
  await store.submitQuestion(branchId);
  await flushPromises();
  list.mockImplementationOnce(async () => {
    await pending;
    return [];
  });
  const empty = store.loadBranchDrafts(branchId);
  store.setDraft(branchId, '第二问');
  await store.flushQuestionDraftSync(branchId);
  const saved = store.getQuestionDraft(branchId).draftId;
  release();
  await Promise.all([stale, empty]);
  expect(store.getDraft(branchId)).toBe('第二问');
  expect(store.getQuestionDraft(branchId).draftId).toBe(saved);
  expect(saved).not.toBe(old[0].draft_id);
});

it('AC-26 改用默认模型点选即生效，保留草稿且不发送', async () => {
  const branches = useBranchStore();
  const settings = useSettingsStore();
  const target = settings.modelsFor('codex')[0];
  settings.accountSettings!.harness_preferences.codex.default = { model: target.id, effort: null };
  branches.branchesById[branchId].next_model = 'gone';
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const view = open();
  await view.get('textarea').setValue('保留草稿');
  await view.get(send).trigger('click');
  await flushPromises();
  const button = view.get('[role="alert"]').findAll('button').find((b) => b.text().includes('改用默认模型'))!;
  await button.trigger('click');
  await flushPromises();
  expect(branches.combo(branchId)).toMatchObject({ model: target.id, effort: null });
  expect(view.get('textarea').element.value).toBe('保留草稿');
  expect(submit).toHaveBeenCalledOnce();
});

it.each(['refreshing', 'stale', 'failed'] as const)('目录 %s 时直接发送原选择，不主动复检或重复提交', async (state) => {
  const settings = useSettingsStore();
  const entry = settings.registered.get('codex')!;
  const original = entry.models;
  Object.assign(entry, {
    available: false,
    catalog_state: 'loading',
    reason: 'CATALOG_LOADING',
    models: [],
  });
  const view = open();
  const input = view.get('textarea');
  await input.setValue('原始问题');
  expect(view.find('[data-testid="harness-setup"]').exists()).toBe(false);
  expect(view.text()).not.toContain('重新登录');
  Object.assign(entry, {
    available: state !== 'failed',
    catalog_state: state,
    reason: state === 'failed' ? 'CATALOG_UNAVAILABLE' : null,
    models: state === 'failed' ? [] : original,
  });
  for (const model of entry.models) model.catalog_state = state;
  await flushPromises();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const query = vi.spyOn(mock.api, 'queryModels');
  await view.get(send).trigger('click');
  await input.trigger('keydown', { key: 'Enter' });
  await flushPromises();
  expect(query.mock.calls.some(([, body]) => body.prepare)).toBe(false);
  expect(submit).toHaveBeenCalledTimes(1);
  expect(submit.mock.calls[0][1].question).toBe('原始问题');
});

it('AC-48 关闭默认引导后发送键入队，可引导单条并自动发送剩余问题',async()=>{
  useSettingsStore().setDefaultSteer(false);
  vi.useFakeTimers();
  const store=useBranchStore();
  const view=open();
  const input=view.get('textarea');
  const submit=vi.spyOn(mock.api,'submitQuestion');
  await input.setValue('正在回答');
  await view.get(send).trigger('click');
  await flushPromises();
  await input.setValue('正常追问');
  await input.trigger('keydown', { key: 'Enter' });
  await flushPromises();
  expect(view.find(stop).exists()).toBe(true);
  expect(input.element.value).toBe('');
  expect(store.questionQueues[branchId]?.items.map((x) => x.question)).toEqual(['正常追问']);
  await input.setValue('请先检查');
  await view.get(send).trigger('click');
  await flushPromises();
  const q = store.questionQueues[branchId]!;
  expect(q.items).toHaveLength(2);
  const active = useRunStore().getActiveRunForBranch(branchId)!;
  const list = mount(QuestionQueue, { props: { branchId } });
  await list.get('[aria-label="引导第 2 个排队问题"]').trigger('click');
  await flushPromises();
  expect(store.questionQueues[branchId].items.map((x) => x.question)).toEqual(['正常追问']);
  expect(mock.state.runs[active.run_id].guidance?.[0].question).toBe('请先检查');
  await vi.advanceTimersByTimeAsync(30000);
  await flushPromises();
  expect(submit.mock.calls.map(([, q]) => q.question)).toEqual(['正在回答', '正常追问']);
  view.unmount();
});

it('AC-48 旧服务仍可排队，回执丢失只核实一次，撤回和取回不会覆盖新稿', async () => {
  delete useSettingsStore().accountCapabilities!.queue_prefer_steer;
  vi.useFakeTimers();
  const composer = open();
  const queue = mount(QuestionQueue, { props: { branchId } });
  const input = composer.get('textarea');
  await input.setValue('A');
  await composer.get(send).trigger('click');
  await flushPromises();
  const submit = mock.api.queueCommand;
  const writes = vi.spyOn(mock.api, 'queueCommand').mockImplementationOnce(async (...args) => {
    await submit(...args);
    throw responseError(504);
  });
  const lookup = vi.spyOn(mock.api, 'queueReceipt');
  await input.setValue('B');
  await composer.get(send).trigger('click');
  await flushPromises();
  expect(lookup).toHaveBeenCalledTimes(1);
  expect(writes).toHaveBeenCalledTimes(1);
  expect(writes.mock.calls[0][1].body).not.toHaveProperty('prefer_steer');
  await input.setValue('D');
  await queue.get('[aria-label="撤回第 1 个排队问题"]').trigger('click');
  await flushPromises();
  expect(input.element.value).toBe('D');
  expect(queue.get('details button').attributes('disabled')).toBeDefined();
  await input.setValue('');
  await useBranchStore().flushQuestionDraftSync(branchId);
  await flushPromises();
  await queue.get('details button').trigger('click');
  await flushPromises();
  expect(input.element.value).toBe('B');
  expect(queue.find('[data-question-queue]').exists()).toBe(false);
});

it('AC-48 默认引导新消息，显示在当时已生成的回复内容之后，后续回复继续显示在其下方', async () => {
  vi.useFakeTimers();
  const composer = open();
  const input = composer.get('textarea');
  await input.setValue('分析这个项目');
  await composer.get(send).trigger('click');
  await flushPromises();
  const active = useRunStore().getActiveRunForBranch(branchId)!;
  // 等首段回复内容出现后再发起引导
  await vi.advanceTimersByTimeAsync(250);
  await flushPromises();
  expect(useRunStore().runsById[active.run_id].text.trim().length).toBeGreaterThan(0);

  await input.setValue('先别改数据库');
  await composer.get(send).trigger('click');
  await flushPromises();
  expect(useBranchStore().questionQueues[branchId]?.items ?? []).toHaveLength(0);

  const guidedRun = useRunStore().runsById[active.run_id];
  const note = guidedRun.guidance?.[0];
  expect(note?.question).toBe('先别改数据库');
  expect(note?.answer_offset).toBeGreaterThan(0);

  const turn = useBranchStore().branchesById[branchId].turns.at(-1)!;
  const bubble = mount(MessageBubble, {
    props: {
      branchId,
      questionMessageId: turn.question_message_id,
      questionText: turn.question_text,
      questionCreatedAt: turn.question_created_at,
      version: null,
      activeRun: guidedRun,
      isLastTurn: true,
    },
  });
  await flushPromises();

  // 引导刚接收时位于当前回复内容之后，而不是紧贴原问题气泡
  const answerEl = bubble.get('[data-testid="answer-bubble"]').element;
  const slot = answerEl.querySelector('[data-guidance-slot] [data-queue-item]');
  expect(slot).not.toBeNull();
  const beforeProse = answerEl.querySelector('.curio-prose');
  expect(beforeProse).not.toBeNull();
  expect(beforeProse!.compareDocumentPosition(slot!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

  // 后续流式回复继续出现在引导气泡之后
  await vi.advanceTimersByTimeAsync(500);
  await flushPromises();
  await bubble.setProps({ activeRun: { ...useRunStore().runsById[active.run_id] } });
  await flushPromises();
  const proses = answerEl.querySelectorAll('.curio-prose');
  expect(proses.length).toBeGreaterThanOrEqual(2);
  expect(slot!.compareDocumentPosition(proses[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(proses[1].textContent?.trim().length).toBeGreaterThan(0);
});

it('电脑缩到手机宽度后原草稿仍可用发送快捷键提交', async ({ onTestFinished }) => {
  onTestFinished(() => { vi.unstubAllGlobals(); });
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const view = open();
  const input = view.get('textarea');
  await input.setValue('保留草稿');
  vi.stubGlobal('innerWidth', 390);
  window.dispatchEvent(new Event('resize'));
  await flushPromises();
  expect(view.get('textarea').element).toBe(input.element);
  await input.trigger('keydown', { key: 'Enter' });
  await flushPromises();
  expect(submit).toHaveBeenCalledOnce();
  expect(submit.mock.calls[0][1].question).toBe('保留草稿');
});

it.each(['enter', 'ctrl_enter'] as const)('手机回车可换行，仅发送按钮提交（%s）', async (shortcut) => {
  mobileViewport(390);
  try {
    useSettingsStore().setSendShortcut(shortcut);
    const submit = vi.spyOn(mock.api, 'submitQuestion');
    const view = open();
    const input = view.get('textarea');
    expect(input.attributes('enterkeyhint')).toBe('enter');
    await input.setValue('第一行');

    for (const modifiers of [{}, { ctrlKey: true }, { metaKey: true }]) {
      const enter = new KeyboardEvent('keydown', {
        key: 'Enter',
        bubbles: true,
        cancelable: true,
        ...modifiers,
      });
      expect(input.element.dispatchEvent(enter)).toBe(true);
    }
    expect(submit).not.toHaveBeenCalled();

    // 测试 DOM 不执行按键的默认编辑行为，模拟原生换行后的输入。
    await input.setValue('第一行\n第二行');
    await view.get(send).trigger('click');
    await flushPromises();
    expect(submit).toHaveBeenCalledOnce();
    expect(submit.mock.calls[0][1].question).toBe('第一行\n第二行');
  } finally {
    vi.unstubAllGlobals();
  }
});

it('AC-56 手机点开、选择和关闭引用会话不唤起输入，主动搜索和 @ 仍可用', async () => {
  mobileViewport(390);
  try {
    const view = open();
    const input = view.get('textarea').element;
    const body = new DOMWrapper(document.body);
    const dialog = '[role="dialog"][aria-label="引用会话"]';
    input.focus();
    expect(view.find('button[aria-label="引用会话"]').exists()).toBe(false);
    await view.get(toggle).trigger('click');
    await flushPromises();
    const menu = body.get('[data-testid="composer-tools"]');
    const buttons = menu.findAll('button');
    const labels = buttons.map(button => button.text());
    const index = labels.indexOf('引用会话');
    expect(labels[index - 1]).toBe('已引用的会话');
    expect(labels.indexOf('添加文件')).toBeGreaterThan(index);
    await buttons[index]!.trigger('click');
    await flushPromises();
    expect(view.get(toggle).attributes('aria-expanded')).toBe('false');
    const picker = body.get(dialog);
    const search = picker.get('input');
    expect(document.activeElement).not.toBe(input);
    expect(document.activeElement).not.toBe(search.element);

    search.element.focus();
    expect(document.activeElement).toBe(search.element);
    await search.setValue('寄存器');
    search.element.blur();
    await picker.get('button[title^="寄存器分配基础"]').trigger('click');
    await flushPromises();
    expect(view.find('[aria-label="移除 寄存器分配基础"]').exists()).toBe(true);
    expect(document.activeElement).not.toBe(search.element);
    await picker.get('button[aria-label="关闭"]').trigger('click');
    await flushPromises();
    expect(body.find(dialog).exists()).toBe(false);
    expect(document.activeElement).not.toBe(input);

    input.focus();
    input.dispatchEvent(
      new InputEvent('beforeinput', { data: '@', inputType: 'insertText', bubbles: true, cancelable: true }),
    );
    await flushPromises();
    expect(document.activeElement).toBe(body.get(dialog).get('input').element);
    await body.get(dialog).trigger('keydown', { key: 'Escape' });
    await flushPromises();
    expect(body.find(dialog).exists()).toBe(false);
    expect(document.activeElement).not.toBe(input);
  } finally {
    vi.unstubAllGlobals();
  }
});

it('AC-56 跨会话交流支持 @ 搜索、键盘多选、去重和只发送引用', async () => {
  const view = open();
  const input = view.get('textarea');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const mention = () => input.element.dispatchEvent(
    new InputEvent('beforeinput', { data: '@', inputType: 'insertText', bubbles: true, cancelable: true }),
  );
  expect(view.find('button[aria-label="引用会话"]').exists()).toBe(false);
  await view.get(toggle).trigger('click');
  await flushPromises();
  const menu = new DOMWrapper(document.body).get('[data-testid="composer-tools"]');
  const buttons = menu.findAll('button');
  const index = buttons.findIndex(button => button.text() === '引用会话');
  expect(buttons[index - 1]?.text()).toBe('已引用的会话');
  await buttons[index]!.trigger('click');
  await flushPromises();
  const picker = new DOMWrapper(document.body).get('[role="dialog"][aria-label="引用会话"]');
  expect(document.activeElement).toBe(picker.get('input').element);
  await picker.get('button[aria-label="关闭"]').trigger('click');
  await flushPromises();
  expect(document.activeElement).toBe(input.element);
  await input.setValue('me');
  expect(mention()).toBe(true);
  await input.setValue('');
  expect(mention()).toBe(false);
  await flushPromises();
  const dialog = new DOMWrapper(document.body).get('[role="dialog"]');
  const search = dialog.get('input');
  await search.setValue('寄存器');
  expect(dialog.text()).toContain('寄存器分配基础');
  await search.trigger('keydown', { key: 'Enter', isComposing: true });
  expect(view.text()).not.toContain('寄存器分配基础');
  await search.trigger('keydown', { key: 'Enter' });
  await search.trigger('keydown', { key: 'Enter' });
  expect(view.findAll('[aria-label="移除 寄存器分配基础"]')).toHaveLength(1);
  expect(
    view.get('[aria-label="移除 寄存器分配基础"]').element.parentElement?.querySelector(
      '[data-model-icon="chatgpt"]',
    ),
  ).toBeTruthy();
  await search.setValue('图着色');
  await search.trigger('keydown', { key: 'Enter' });
  expect(submit).not.toHaveBeenCalled();
  expect(input.element.value).toBe('');
  await dialog.trigger('keydown', { key: 'Escape' });
  await view.get(send).trigger('click');
  await flushPromises();
  expect(submit).toHaveBeenCalledOnce();
  expect(submit.mock.calls[0][1].references).toHaveLength(2);
  expect(view.text()).not.toContain('寄存器分配基础');
  const branch = await mock.api.getBranch(branchId);
  const turn = branch.turns.at(-1)!;
  const bubble = mount(MessageBubble, {
    props: {
      branchId,
      questionMessageId: turn.question_message_id,
      questionCreatedAt: turn.question_created_at,
      questionText: turn.question_text,
      questionFiles: turn.question_files,
      version: null,
    },
  });
  const label = bubble.get('[data-session-note="shared"]');
  expect(label.text()).toContain('寄存器分配基础');
  expect(label.findAll('[data-model-icon]')).toHaveLength(2);
  expect(bubble.text()).not.toContain('引用');
  expect(label.text()).not.toContain('本机');
  const project = turn.question_files!.session_message!.reference_sessions![0].project!;
  expect(label.text()).not.toContain(project);
  await label.trigger('click');
  expect(label.text()).toContain(project);
  expect(label.text()).not.toContain('本机');
  await label.trigger('click');
  expect(label.text()).not.toContain(project);
  const remote = {
    name: '场地与摊位',
    project: '周末市集',
    remote_device: 'Mac mini',
    directory_name: 'market-map',
    icon_color: '#8057DE',
  };
  await bubble.setProps({
    questionFiles: {
      ...turn.question_files!,
      session_message: {
        ...remote,
        direction: 'received',
        content: '一\n二\n三\n四\n五',
        references: [],
      },
    },
  });
  const received = bubble.get('[data-session-note="received"]');
  const compact = received.get('[data-model-icon]').element.parentElement!;
  expect(compact.textContent).toContain(remote.remote_device);
  expect(compact.textContent).toContain(remote.name);
  expect(received.text()).not.toContain(remote.project);
  await received.trigger('click');
  expect(received.text()).toContain(remote.project);
  expect(received.text()).toContain(remote.directory_name);
  expect(received.text().split(remote.remote_device)).toHaveLength(2);
});

it('AC-60 在原选区插入文件，切页保留搜索，整体删除撤销并发送码点区间', async () => {
  const projects = useProjectStore();
  useTimelineStore().workspaces[branchId] = {
    id: 'auto', project_id: projects.currentId, environment: 'Curio', path: '/work',
  };
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const development = vi.spyOn(mock.api, 'development');
  const view = open();
  const input = view.get('textarea');
  await input.setValue(' 📁替换 src/main.ts ');
  input.element.setSelectionRange(3, 5);
  const before = (inputType: string, data?: string) =>
    input.element.dispatchEvent(new InputEvent('beforeinput', { data, inputType, bubbles: true, cancelable: true }));
  expect(before('insertText', '@')).toBe(false);
  await flushPromises();
  const dialog = new DOMWrapper(document.body).get('[role=dialog]');
  const search = dialog.get('input');
  await search.setValue('mnts');
  await search.trigger('keydown', { key: 'ArrowLeft' });
  await flushPromises();
  expect(dialog.get('[aria-selected=true]').text()).toBe('会话');
  await search.trigger('keydown', { key: 'ArrowRight' });
  await flushPromises();
  expect(search.element.value).toBe('mnts');
  expect(development.mock.calls.at(-1)?.[1]).toEqual({
    action: 'search', project_id: projects.currentId, development_id: 'auto', branch_id: branchId, query: 'mnts',
  });
  await search.trigger('keydown', { key: 'Enter' });
  await flushPromises();
  expect(input.element.value).toBe(' 📁src/main.ts src/main.ts ');
  expect(input.element.selectionStart).toBe(14);
  expect(view.findAll('.inline-path')).toHaveLength(1);
  await input.trigger('keydown', { key: 'ArrowLeft' });
  expect(input.element.selectionStart).toBe(3);
  await input.trigger('keydown', { key: 'ArrowRight' });
  expect(before('deleteContentBackward')).toBe(false);
  await flushPromises();
  expect(input.element.value).toBe(' 📁 src/main.ts ');
  await input.trigger('keydown', { key: 'z', ctrlKey: true });
  await flushPromises();
  expect(view.get('.inline-path').text()).toBe('src/main.ts');
  await input.trigger('keydown', { key: 'z', ctrlKey: true, shiftKey: true });
  expect(view.find('.inline-path').exists()).toBe(false);
  await input.trigger('keydown', { key: 'z', ctrlKey: true });
  await flushPromises();
  expect(input.element.value).toBe(' 📁src/main.ts src/main.ts ');
  await view.get(send).trigger('click');
  await flushPromises();
  expect(submit.mock.calls[0]?.[1]).toMatchObject({
    question: '📁src/main.ts src/main.ts',
    path_spans: [{ start: 1, end: 12, kind: 'file' }],
  });
  const turn = (await mock.api.getBranch(branchId)).turns.at(-1)!;
  expect(turn.path_spans).toEqual(submit.mock.calls[0][1].path_spans);
});
