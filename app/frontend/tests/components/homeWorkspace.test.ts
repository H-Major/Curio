import { mobileViewport } from '../mobileViewport';
import { DOMWrapper, flushPromises } from '@vue/test-utils';
import { nextTick } from 'vue';
import { expect, it, vi } from 'vitest';
import { CHATS } from '@/engine/catalog';
import { hasPendingWork } from '@/composables/useLauncherUpdates';
import { useBranchStore, useProjectStore, useSettingsStore, useTreeStore } from '@/stores';
import type { QuotaUsage } from '@/types/api';
import { openChild } from '../openChild';
import { deferred, workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture();
const newSession = '[aria-label$="中新建会话"]';
const home = '[data-testid="home-workspace"]';
const centered = '[data-testid="first-question-layout"]';
const input = '[data-testid="composer-section"] textarea';
const send = '[data-testid="composer-send-button"]';
const harness = '[data-testid="composer-harness"]';
const toolsButton = '[data-testid="composer-toggle"]';

it.each(['settings', 'capabilities'] as const)(
  'LAT-13 preserves typing and focus while %s load',
  async (pending) => {
    useSettingsStore().resetBackendCache();
    const api = workspace.mock.api;
    const gate = deferred<void>();
    const afterGate = <T>(read: () => Promise<T>) => async () => {
      await gate.promise;
      return read();
    };
    if (pending === 'settings') {
      const read = api.getPersonalSettings;
      vi.spyOn(api, 'getPersonalSettings').mockImplementation(afterGate(read));
    } else {
      const read = api.getAccountCapabilities;
      vi.spyOn(api, 'getAccountCapabilities').mockImplementation(afterGate(read));
    }
    const create = vi.spyOn(api, 'catalog');
    const { app } = await workspace.open('/app');
    const box = app.get<HTMLTextAreaElement>(input);
    box.element.focus();
    await box.setValue('能力还在读取');
    if (pending === 'settings') await box.trigger('keydown', { key: 'Enter' });
    expect(app.get<HTMLButtonElement>(send).element.disabled).toBe(pending === 'settings');
    expect(app.find('[data-testid=harness-setup]').exists()).toBe(false);
    gate.resolve();
    await flushPromises();
    expect(app.get(input).element).toBe(box.element);
    expect(document.activeElement).toBe(box.element);
    expect(box.element.value).toBe('能力还在读取');
    expect(app.get<HTMLButtonElement>(send).element.disabled).toBe(false);
    expect(create).not.toHaveBeenCalled();
  },
);

it.each(['pending', 'failed'] as const)('LAT-13 sends with the saved choice when capabilities are %s', async (state) => {
  useSettingsStore().resetBackendCache();
  const api = workspace.mock.api;
  const gate = deferred<void>();
  const capabilities = api.getAccountCapabilities;
  vi.spyOn(api, 'getAccountCapabilities').mockImplementation(async () => {
    await gate.promise;
    if (state === 'failed') throw new Error('模型目录读取失败');
    return capabilities();
  });
  const submit = vi.spyOn(api, 'submitQuestion');
  try {
    const { app } = await workspace.open('/app');
    if (state === 'failed') {
      gate.resolve();
      await flushPromises();
      expect(app.text()).not.toContain('未能加载提问设置');
    }
    await app.get(input).setValue('照常发送');
    expect(app.get<HTMLButtonElement>(send).element.disabled).toBe(false);
    await app.get(send).trigger('click');
    await vi.waitFor(() => expect(submit).toHaveBeenCalledOnce());
    expect(submit.mock.calls[0][1]).toMatchObject({
      question: '照常发送', harness_id: 'codex', model: 'gpt-6-luna', effort: 'low',
    });
  } finally {
    gate.resolve();
    await flushPromises();
  }
});

it('prefetches quota without a branch and refreshes stale readings only on events or reset', async () => {
  vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] });
  const first = deferred<QuotaUsage>();
  const api = workspace.mock.api;
  const query = vi.spyOn(api, 'getQuota').mockReturnValueOnce(first.promise);
  const branch = vi.spyOn(api, 'getBranchUsage');
  const { app, mock } = await workspace.open('/app');
  const toggle = app.get('[data-testid="composer-toggle"]');
  const tools = () => new DOMWrapper(document.body).get('[data-testid="composer-tools"]').text();
  expect(query.mock.calls).toEqual([['codex', 'gpt-6-luna']]);
  expect(branch).not.toHaveBeenCalled();

  await toggle.trigger('click');
  window.dispatchEvent(new Event('online'));
  const until = Date.now() + 300_000;
  const reset = until + 60_000;
  first.resolve({
    ...mock.state.quota,
    fresh_until: { five_hour: until, week: until },
    resets_at: { five_hour: reset, week: reset },
  });
  await flushPromises();
  expect(tools()).toContain('42%');
  await toggle.trigger('click');
  await toggle.trigger('click');
  await flushPromises();
  expect(query).toHaveBeenCalledTimes(1);
  await toggle.trigger('click');
  await vi.advanceTimersByTimeAsync(300_001);
  expect(query).toHaveBeenCalledTimes(1);

  query.mockRejectedValueOnce(new Error('offline'));
  await toggle.trigger('click');
  await flushPromises();
  expect(query).toHaveBeenCalledTimes(2);
  expect(tools()).toContain('42%');
  const renewed = deferred<QuotaUsage>();
  query.mockReturnValueOnce(renewed.promise);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(query).toHaveBeenCalledTimes(3);
  expect(tools()).not.toContain('42%');
  renewed.resolve({ ...mock.state.quota, seq: 16, week_percent: 0 });
  await flushPromises();
  expect(tools()).toContain('0%');
  window.dispatchEvent(new Event('online'));
  expect(query).toHaveBeenCalledTimes(3);
});

it('PJ-03a opens New chat on /app and restores recent position only on project entry', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  const recent = { treeId: 'tree-recursion', branchId: 'b-tco' };
  projects.remember('default', recent);
  const read = vi.spyOn(workspace.mock.api, 'getTree');
  const create = vi.spyOn(workspace.mock.api, 'catalog');
  const { app, router } = await workspace.open('/app');
  expect(router.currentRoute.value.fullPath).toBe('/app');
  expect(app.get(home + ' header').text()).toContain('新聊天');
  expect(app.get('#new-chat').attributes('aria-current')).toBe('page');
  expect(app.get(home + ' ' + centered + ' h1').text()).toBe('我们从哪里开始？');
  expect(app.find('[id^="branch-row-"]').exists()).toBe(true);
  expect(app.get(newSession).attributes('aria-current')).toBeUndefined();
  expect(app.find('.branch-tree [aria-current="page"]').exists()).toBe(false);
  expect(read).not.toHaveBeenCalled();
  expect(create).not.toHaveBeenCalled();
  expect(projects.recent('default')).toEqual(recent);

  await router.push('/projects/default');
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe('/trees/tree-recursion/branches/b-tco');
  router.back();
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe('/app');
  expect(useTreeStore().currentTreeId).toBeNull();
  expect(useBranchStore().currentBranchId).toBeNull();
  expect(projects.currentId).toBe(CHATS);
  expect(app.find(home).exists()).toBe(true);
  expect(projects.recent('default')).toEqual(recent);
});

it('PJ-03a keeps New chat separate from the last empty project across refreshes', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  const { target_id: id } = await projects.command({ kind: 'create_project', title: '空项目' });
  projects.remember(id!);
  projects.currentId = '';
  const { app, router, mock } = await workspace.open('/app');
  expect(projects.currentId).toBe(CHATS);
  expect(projects.last()).toBe(id);
  expect(useTreeStore().trees).toHaveLength(0);
  const read = vi.spyOn(mock.api, 'listTrees');
  await app.get(input).setValue('暂存');
  projects.invalidate();
  await vi.waitFor(() => expect(read).toHaveBeenCalled());
  await flushPromises();
  expect(projects.currentId).toBe(CHATS);
  expect(projects.last()).toBe(id);
  expect(router.currentRoute.value.fullPath).toBe('/app');
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('暂存');

  await router.push('/projects/' + id);
  await flushPromises();
  const plus = app.get(newSession).element;
  expect(projects.currentId).toBe(id);
  expect(app.get<HTMLTextAreaElement>(home + ' textarea').element.value).toBe('');
  await app.get(input).setValue('项目首问');
  expect(useTreeStore().trees).toHaveLength(0);
  await app.get(send).trigger('click');
  await flushPromises();
  const branch = router.currentRoute.value.params.branchId;
  expect(app.find('#branch-row-' + branch + ' [aria-current="page"]').exists()).toBe(true);
  await app.get(newSession).trigger('click');
  await flushPromises();
  expect(app.get(newSession).element).toBe(plus);
  expect(app.get('.branch-tree [aria-current="page"]').text()).toContain('新建对话');
  expect(app.get<HTMLTextAreaElement>(centered + ' textarea').element.value).toBe('');
  expect(app.findAll('.branch-tree [id^="branch-row-"]')).toHaveLength(2);
});

it('PJ-03a never substitutes the last child draft for /app and keeps its explicit link usable', async () => {
  const branches = useBranchStore();
  await useTreeStore().fetchTrees();
  await branches.loadBranch('b-root');
  const child = await openChild('b-root', {
    kind: 'answer',
    message_version_id: branches.branchesById['b-root'].turns[0].active_answer_version_id!,
  });
  branches.updateChild({ question: '仅属于此分支的草稿' });
  await branches.flushChildDraftSync(child);
  const position = { treeId: 'tree-recursion', branchId: 'b-root', draftId: child.draftId! };
  const projects = useProjectStore();
  projects.remember('default', position);
  const { app, router } = await workspace.open('/app');
  expect(branches.childSession).toBeNull();
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('');
  expect(projects.recent('default')).toEqual(position);
  await router.push('/trees/tree-recursion/branches/b-root?draft=' + position.draftId);
  await flushPromises();
  expect(branches.childSession?.question).toBe('仅属于此分支的草稿');
  const pane = app.get('[data-testid="child-pane"] ' + centered);
  expect(pane.get('h1').text()).toBe('我们从哪里开始？');
  expect(pane.get('textarea').element.value).toBe('仅属于此分支的草稿');
  expect(pane.find('[data-testid="source-quote-content"]').exists()).toBe(false);
  expect(pane.find('[data-testid="child-draft-discard"]').exists()).toBe(true);
});

it('IN-02 shows both controls on the first New chat render and keeps the known draft choice', async () => {
  const { app, mock } = await workspace.open();
  // This draft has no Harness yet, even though a new root would preselect one.
  await useTreeStore().openSession(CHATS, null);
  await useProjectStore().list(CHATS);
  const gate = deferred<void>();
  const catalog = mock.api.catalog;
  vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return catalog(...args);
  });
  await app.get('#new-chat').trigger('click');
  const pending = app.get('[data-testid="pending-session"]');
  const field = pending.get<HTMLTextAreaElement>('textarea').element;
  expect(field.readOnly).toBe(false);
  expect(pending.get<HTMLButtonElement>(toolsButton).element.disabled).toBe(true);
  expect(pending.get<HTMLButtonElement>(harness).element.disabled).toBe(true);
  expect(pending.get(harness).text()).toBe('请选择模型');
  expect(pending.find(send).exists()).toBe(false);
  const title = pending.get('header').text();
  const mode = '[data-testid="view-mode-toggle"]';
  await pending.get(mode).trigger('click');
  field.focus();
  field.blur();
  gate.resolve();
  await flushPromises();
  expect(app.find('[data-testid="pending-session"]').exists()).toBe(false);
  expect(app.get('.workspace-header').text()).toBe(title);
  expect(app.get(mode).attributes('aria-pressed')).toBe('true');
  expect(app.get<HTMLButtonElement>(toolsButton).element.disabled).toBe(false);
  expect(app.get<HTMLButtonElement>(harness).element.disabled).toBe(false);
  expect(app.get(harness).text()).toBe('请选择模型');
  expect(document.activeElement).not.toBe(app.get(input).element);
});

it('IN-02 centers a blank session until sending and restores the original editor on rejection', async () => {
  const { app } = await workspace.open('/app');
  await app.get(newSession).trigger('click');
  await flushPromises();
  expect(app.get(centered + ' h1').text()).toBe('我们从哪里开始？');
  const field = app.get<HTMLTextAreaElement>(centered + ' textarea');
  await field.setValue('[超限] 保留首问');
  await app.get(toolsButton).trigger('click');
  await app.get(centered).trigger('pointerdown');
  expect(app.get(toolsButton).attributes('aria-expanded')).toBe('false');
  const capsule = app.get<HTMLButtonElement>(harness).element;
  await app.get(send).trigger('click');
  expect(app.find(centered).exists()).toBe(false);
  expect(app.get('[data-pending]').text()).toBe('[超限] 保留首问');
  expect(app.get(send).attributes('aria-busy')).toBe('true');
  expect(app.get(harness).element).toBe(capsule);
  expect(capsule.disabled).toBe(true);
  expect(app.find(toolsButton).exists()).toBe(true);
  await flushPromises();
  expect(app.get<HTMLButtonElement>(harness).element.disabled).toBe(false);
  expect(app.get(centered + ' textarea').element).toBe(field.element);
  expect(field.element.value).toBe('[超限] 保留首问');

  await field.setValue('可以发送的首问');
  await app.get(send).trigger('click');
  await flushPromises();
  expect(app.find(centered).exists()).toBe(false);
  expect(app.get(input).element).toBe(field.element);
  expect(app.get('[data-testid="question-bubble"]').text()).toContain('可以发送的首问');
});

it('IN-02 桌面和窄屏加号菜单均显示回答篇幅、文件与用量', async () => {
  const { app } = await workspace.open('/app');
  await app.get(toolsButton).trigger('click');
  await flushPromises();
  const menu = new DOMWrapper(document.body).get('[data-testid="composer-tools"]');
  expect(menu.classes()).toContain('composer-options-popover');
  expect(menu.classes()).toContain('relative');
  expect(menu.find('[data-testid="composer-tools-main"]').exists()).toBe(true);
  expect(menu.find('[data-field]').exists()).toBe(false);
  expect(menu.find('input[type="range"]').exists()).toBe(false);
  expect(menu.get('[aria-label="回答篇幅"]').findAll('button')).toHaveLength(4);
  expect(menu.find('[data-testid="composer-attach-button"]').exists()).toBe(true);

  try {
    mobileViewport(959);
    window.dispatchEvent(new Event('resize'));
    await nextTick();
    expect(menu.find('[data-field]').exists()).toBe(false);
    expect(menu.find('input[type="range"]').exists()).toBe(false);
    expect(menu.get('[aria-label="回答篇幅"]').findAll('button')).toHaveLength(4);
    expect(menu.find('[data-testid="composer-attach-button"]').exists()).toBe(true);
  } finally {
    vi.unstubAllGlobals();
    window.dispatchEvent(new Event('resize'));
  }
});

it('uses the sidebar model in the drag preview and rolls back a failed model change', async () => {
  const { app, mock } = await workspace.open('/trees/tree-recursion/branches/b-linear');
  const trigger = app.get(harness);
  const row = app.get('[data-branch-id="b-linear"]:has([data-model-icon])');
  const gate = deferred<never>();
  vi.spyOn(mock.api, 'savePreference').mockReturnValueOnce(gate.promise);
  const model = useSettingsStore().registered.get('codex')!.models[1];
  model.native_id = 'platform/gemini-4';
  model.supports_effort = false;
  await trigger.trigger('click');
  await flushPromises();
  const panel = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
  await panel.get('[data-testid="model-picker-trigger"]').trigger('click');
  await panel.get(`[data-testid="model-option-${model.id}"]`).trigger('click');
  await flushPromises();
  for (const item of [trigger, row]) expect(item.find('[data-model-icon="gemini"]').exists()).toBe(true);

  const setDragImage = vi.fn<(preview: HTMLElement) => void>();
  await row.get('button[draggable="true"]').trigger('dragstart', {
    dataTransfer: { setData: vi.fn(), setDragImage },
  });
  expect(setDragImage).toHaveBeenCalledOnce();
  const [[preview]] = setDragImage.mock.calls;
  expect(preview.firstElementChild?.querySelector('[data-model-icon="gemini"]')).toBeInstanceOf(HTMLElement);
  expect(preview.lastElementChild?.textContent).toBe(useBranchStore().branchesById['b-linear'].title);

  gate.reject(new Error('保存失败'));
  await flushPromises();
  for (const item of [trigger, row]) expect(item.find('[data-model-icon="chatgpt"]').exists()).toBe(true);
});

it('IN-02 changes next-question options in both menus without expanding the composer', async () => {
  const { app } = await workspace.open('/app');
  const capsule = app.get('[data-testid="composer-harness"]');
  await capsule.trigger('click');
  await flushPromises();
  const panel = document.querySelector<HTMLElement>('[data-testid="composer-options"]')!;
  async function choose(name: string, value: string) {
    panel.querySelector<HTMLButtonElement>(`[data-testid="${name}-picker-trigger"]`)!.click();
    await nextTick();
    panel.querySelector<HTMLButtonElement>(`[data-testid="${name}-option-${value}"]`)!.click();
    await flushPromises();
  }
  await choose('harness', 'codex');
  await choose('model', 'gpt-5.4');
  const slider = panel.querySelector<HTMLInputElement>('input[type="range"]')!;
  slider.value = '1';
  slider.dispatchEvent(new Event('input'));
  await nextTick();
  expect(slider.getAttribute('aria-valuetext')).toBe('Medium');
  expect(useBranchStore().homeDrafts[CHATS]?.choice?.model).not.toBe('gpt-5.4');
  slider.value = '2';
  slider.dispatchEvent(new Event('change'));
  await nextTick();
  expect(panel.querySelector('[aria-label="回答篇幅"]')).toBeNull();
  await capsule.trigger('click');
  expect(document.body.contains(panel)).toBe(false);
  const tools = app.get('[data-testid="composer-toggle"]');
  await tools.trigger('click');
  const toolsMenu = new DOMWrapper(document.body).get('[data-testid="composer-tools"]');
  await toolsMenu.get('[data-testid="verbosity-option-concise"]').trigger('click');
  expect(tools.attributes('aria-expanded')).toBe('true');
  expect(useBranchStore().homeDrafts[CHATS]).toMatchObject({
    choice: { harnessId: 'codex', model: 'gpt-5.4', effort: 'high' },
    verbosity: 'concise',
  });
  await tools.trigger('click');
  expect(document.body.contains(toolsMenu.element)).toBe(false);
});

it('PJ-03a keeps edits local and sends the first question with its options exactly once', async () => {
  const { app, router, mock } = await workspace.open('/app');
  const create = vi.spyOn(mock.api, 'catalog');
  const draft = vi.spyOn(mock.api, 'createBranchDraft');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  expect(hasPendingWork()).toBe(false);
  async function choose(id: string) {
    const button = document.querySelector<HTMLButtonElement>(`[data-testid="${id}"]`)!;
    expect(button.disabled).toBe(false);
    button.click();
    await nextTick();
  }
  await app.get(input).setValue('从首页发出');
  await choose('composer-harness');
  await flushPromises();
  await choose('model-picker-trigger');
  await choose('model-option-gpt-5.4');
  await new DOMWrapper(document.body).get('[aria-label="思考强度"][type="range"]').setValue('2');
  await choose('composer-harness');
  await choose('composer-toggle');
  await choose('verbosity-option-concise');
  await choose('composer-toggle');
  expect(hasPendingWork()).toBe(true);
  const close = () => document.dispatchEvent(new Event('curio-check-close', { cancelable: true }));
  expect(close()).toBe(true);
  document.documentElement.dataset.curioDesktop = '';
  try {
    expect(close()).toBe(false);
  } finally {
    delete document.documentElement.dataset.curioDesktop;
  }
  expect(create).not.toHaveBeenCalled();
  expect(draft).not.toHaveBeenCalled();
  expect(submit).not.toHaveBeenCalled();
  expect(useBranchStore().questionDraftsByBranch).toEqual({});
  await Promise.all([app.get(send).trigger('click'), app.get(send).trigger('click')]);
  await flushPromises();
  expect(create).toHaveBeenCalledTimes(1);
  expect(router.currentRoute.value.name).toBe('branch');
  expect(useProjectStore().currentId).toBe(CHATS);
  expect(submit).toHaveBeenCalledTimes(1);
  const [id, body] = submit.mock.calls[0];
  expect(id).toBe(router.currentRoute.value.params.branchId);
  expect(body).toMatchObject({
    question: '从首页发出',
    response_verbosity: 'concise',
    model: 'gpt-5.4',
    effort: 'high',
  });
  router.back();
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe('/app');
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('');
  await app.get(input).setValue('沿用刚才的选择');
  await app.get(send).trigger('click');
  await flushPromises();
  const [nextId, nextBody] = submit.mock.calls[1];
  expect(nextId).not.toBe(id);
  expect(nextBody).toMatchObject({
    harness_id: body.harness_id,
    model: body.model,
    effort: body.effort,
  });
});

it('PJ-03a opens a draft for a pasted file without submitting the question', async () => {
  const { app, router, mock } = await workspace.open('/app');
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const file = new File(['mock image'], 'image.png', { type: 'image/png' });
  await app.get(input).setValue('先看图');
  const selectedHarness = app.get(harness).text();
  await app.get(input).trigger('paste', { clipboardData: { files: [file] } });
  const pending = app.get('[data-testid="pending-session"]');
  expect(pending.get<HTMLButtonElement>(toolsButton).element.disabled).toBe(true);
  expect(pending.get(harness).text()).toBe(selectedHarness);
  expect(pending.get<HTMLButtonElement>(send).element.disabled).toBe(true);
  expect(pending.get(send).attributes('aria-busy')).toBe('false');
  await flushPromises();
  expect(router.currentRoute.value.name).toBe('branch');
  const id = String(router.currentRoute.value.params.branchId);
  const slot = useBranchStore().getQuestionDraft(id);
  await vi.waitFor(() => expect(slot.uploads[0]?.state).toBe('ready'));
  expect(slot.question).toBe('先看图');
  expect(submit).not.toHaveBeenCalled();
});

it('PJ-03a preserves the original draft when reusing a blank session', async () => {
  const { app, mock, router } = await workspace.open('/app');
  const { root_branch: root } = await useTreeStore().openSession(
    useProjectStore().currentId,
    mock.state.capabilities.harness_id,
  );
  const draft = await mock.api.createBranchDraft(root.id, { kind: 'question', anchor: null });
  await mock.api.patchDraft(draft.draft_id, { question: '原稿' }, draft.draft_revision);
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const patch = vi.spyOn(mock.api, 'patchDraft');
  await app.get(input).setValue('首页新问题');
  await app.get(send).trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.params.branchId).toBe(root.id);
  const comparing = app.get('[data-testid="pending-session"]');
  expect(comparing.text()).toContain('原稿');
  expect(comparing.get('textarea').element.value).toBe('首页新问题');
  expect(submit).not.toHaveBeenCalled();
  expect(patch).not.toHaveBeenCalled();
});

it('PJ-03a drops the send intent if the user leaves before the new session arrives', async () => {
  const { app, router, mock } = await workspace.open('/app');
  const gate = deferred<void>();
  const catalog = mock.api.catalog;
  vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return catalog(...args);
  });
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const question = '稍后\n再发';
  await app.get(input).setValue(question);
  const selectedHarness = app.get(harness).text();
  app.get<HTMLButtonElement>(send).element.click();
  await nextTick();
  expect(mock.api.catalog).toHaveBeenCalledTimes(1);
  const pending = app.get('[data-testid="pending-session"]');
  expect(pending.get('textarea').element.value).toBe(question);
  expect(pending.get<HTMLButtonElement>(toolsButton).element.disabled).toBe(true);
  expect(pending.get(harness).text()).toBe(selectedHarness);
  expect(pending.get<HTMLButtonElement>(harness).element.disabled).toBe(true);
  expect(pending.text()).not.toContain('暂未保存');
  expect(pending.get<HTMLButtonElement>(send).element.disabled).toBe(true);
  expect(pending.get(send).attributes('aria-busy')).toBe('true');
  expect(pending.get(send).findAll('.curio-status-pulse')).toHaveLength(3);
  const destination = app.get<HTMLElement>('[id^="branch-row-"]').element;
  destination.click();
  await flushPromises();
  gate.resolve();
  await flushPromises();
  expect('branch-row-' + router.currentRoute.value.params.branchId).toBe(destination.id);
  app.get<HTMLButtonElement>('#new-chat').element.click();
  await flushPromises();
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe(question);
  expect(submit).not.toHaveBeenCalled();
});
