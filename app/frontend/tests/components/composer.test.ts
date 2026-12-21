import { workspacePinia } from '../workspaceAccount';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import Composer from '@/components/workspace/Composer.vue';
import { useBranchStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';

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

it('只用＋开合工具，菜单优先响应 Esc，保留选区和多行原文', async () => {
  const view = open();
  const input = view.get('textarea');
  input.element.focus();
  await input.setValue('第一行\n第二行');
  input.element.setSelectionRange(1, 5);
  expect(view.get('.composer-layout').classes()).toContain('stacked');
  expect(view.find('[data-testid="model-picker-trigger"]').exists()).toBe(false);
  const attach = '[data-testid="composer-attach-button"]';
  expect(view.find(attach).exists()).toBe(false);
  await view.get(toggle).trigger('click');
  const picker = vi.spyOn(view.get<HTMLInputElement>('[data-testid="composer-file-input"]').element, 'click');
  await view.get(attach).trigger('click');
  expect(picker).toHaveBeenCalledOnce();
  await view.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
  expect(view.find('[role="menu"]').exists()).toBe(true);
  await input.trigger('keydown', { key: 'Escape' });
  expect(view.find('[role="menu"]').exists()).toBe(false);
  expect(view.get(toggle).attributes('aria-expanded')).toBe('true');
  await input.trigger('keydown', { key: 'Escape' });
  expect(view.get(toggle).attributes('aria-expanded')).toBe('false');
  expect(view.find(attach).exists()).toBe(false);
  expect(view.get('textarea').element).toBe(input.element);
  expect([input.element.selectionStart, input.element.selectionEnd]).toEqual([1, 5]);
  await input.setValue('一行');
  expect(view.get('.composer-layout').classes()).not.toContain('stacked');
});

it('输入法选词、按键连发和提交中的连击均不误发，失败后保留草稿和工具', async () => {
  const view = open();
  const input = view.get('textarea');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  await view.get(toggle).trigger('click');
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
  expect(view.get(toggle).attributes('aria-expanded')).toBe('true');
  expect(view.get(send).attributes('disabled')).toBeUndefined();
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
    await input.trigger('keydown', { key: 'Enter' });
    useSettingsStore().setSendShortcut('ctrl_enter');
    await input.trigger('keydown', { key: 'Enter', ctrlKey: true });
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
  expect(view.get('.composer-text').attributes('data-value')).toBe('下一问');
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
  vi.spyOn(mock.api, 'cancelRun').mockRejectedValueOnce(new Error('停止请求失败'));
  await view.get(stop).trigger('click');
  await flushPromises();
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
