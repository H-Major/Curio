import { responseError } from '@/api/errors';
import { flushPromises } from '@vue/test-utils';
import { nextTick } from 'vue';
import { expect, it, vi } from 'vitest';
import { useBranchStore, useProjectStore, useTreeStore } from '@/stores';
import type { DraftRecord } from '@/types/api';
import { workspaceFixture, deferred } from '../workspaceFixture';

const workspace = workspaceFixture();
const newSession = '[aria-label$="中新建会话"]';
const temp = '[data-testid="pending-session"]';
const composer = '[data-testid="composer-section"] textarea';

it('LAT-03 shares one unresolved session, blocks implicit submission and preserves IME text and selection', async () => {
  const { app, mock, router } = await workspace.open();
  const gate = deferred<void>();
  const original = mock.api.catalog;
  const command = vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return original(...args);
  });
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const create = vi.spyOn(mock.api, 'createBranchDraft');
  await app.get(newSession).trigger('click');
  expect(app.get(temp + ' [data-testid="first-question-layout"] h1').text()).toBe('我们从哪里开始？');
  expect(app.get(temp).find('[class*="animate-spin"]').exists()).toBe(false);
  expect(app.get(temp).text()).not.toContain('暂未保存');
  const field = app.get<HTMLTextAreaElement>(temp + ' textarea');
  const harness = '[data-testid="composer-harness"]';
  const selected = app.get(temp + ' ' + harness).text();
  expect(
    app.get<HTMLButtonElement>(temp + ' [data-testid="composer-toggle"]').element.disabled,
  ).toBe(true);
  field.element.focus();
  const route = router.currentRoute.value;
  await field.setValue('临时文字');
  await field.trigger('keydown', { key: 'Enter' });
  await field.trigger('compositionstart');
  await app.get(newSession).trigger('click');
  expect(app.get(temp + ' textarea').element).toBe(field.element);
  expect(app.get(temp).text()).toContain('暂未保存');
  const send = app.get<HTMLButtonElement>(temp + ' [data-testid="composer-send-button"]');
  expect(send.element.disabled).toBe(true);
  expect(send.attributes('aria-busy')).toBe('false');
  expect(app.findAll(newSession)).toHaveLength(1);
  expect(command).toHaveBeenCalledTimes(1);
  expect(create).not.toHaveBeenCalled();
  expect(router.currentRoute.value).toBe(route);
  gate.resolve();
  await flushPromises();
  expect(app.get(temp + ' textarea').element).toBe(field.element);
  expect(create).not.toHaveBeenCalled();
  await field.setValue('临时的文字');
  field.element.setSelectionRange(1, 3);
  const oldSession = useBranchStore().activeSession!;
  const selection = vi.spyOn(HTMLTextAreaElement.prototype, 'setSelectionRange');
  await field.trigger('compositionend');
  await flushPromises();
  expect(app.find(temp).exists()).toBe(false);
  expect(app.get(harness).text()).toBe(selected);
  const real = app.get<HTMLTextAreaElement>(composer).element;
  expect(real.value).toBe('临时的文字');
  expect(oldSession.selection).toEqual([1, 3]);
  expect(document.activeElement === real).toBe(true);
  expect(selection).toHaveBeenLastCalledWith(1, 3);
  expect([real.selectionStart, real.selectionEnd]).toEqual([1, 3]);
  expect(submit).not.toHaveBeenCalled();
  expect(create).toHaveBeenCalledTimes(1);
});

it('LAT-03 reconciles an interrupted opening with the original key and keeps typed text', async () => {
  const { app, mock } = await workspace.open();
  const original = mock.api.catalog;
  const command = vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    await original(...args);
    throw new DOMException('', 'AbortError');
  });
  await app.get(newSession).trigger('click');
  await app.get(temp + ' textarea').setValue('保留输入');
  await vi.waitFor(() => expect(app.find(temp).exists()).toBe(false));
  expect(command).toHaveBeenCalledTimes(2);
  expect(command.mock.calls[1]).toEqual(command.mock.calls[0]);
  expect(app.get<HTMLTextAreaElement>(composer).element.value).toBe('保留输入');
});

it('LAT-03 shows a reason for empty failures and retries on the next plus click', async () => {
  const { app, mock } = await workspace.open();
  vi.spyOn(mock.api, 'catalog').mockRejectedValueOnce(new Error());
  await app.get(newSession).trigger('click');
  await flushPromises();
  expect(app.get(temp + ' [role=alert]').text()).toBeTruthy();
  await app.get(newSession).trigger('click');
  await flushPromises();
  expect(app.find(temp).exists()).toBe(false);
});

it('LAT-03 compares an existing draft, keeps both after conflict and appends exactly once', async () => {
  const { app, mock } = await workspace.open();
  const {
    root_branch: { id },
  } = await useTreeStore().openSession(
    useProjectStore().currentId,
    mock.state.capabilities.harness_id,
  );
  const initial = await mock.api.createBranchDraft(id, { kind: 'question', anchor: null });
  const old = await mock.api.patchDraft(
    initial.draft_id,
    { question: '原文' },
    initial.draft_revision,
  );
  await app.get(newSession).trigger('click');
  await app.get(temp + ' textarea').setValue('新内容');
  await flushPromises();
  expect(app.get(temp).text()).toContain('原文');
  await mock.api.patchDraft(old.draft_id, { question: '另一端' }, old.draft_revision);
  const patch = vi.spyOn(mock.api, 'patchDraft');
  const button = (label: string) =>
    app
      .get(temp)
      .findAll('button')
      .find((b) => b.text() === label)!;
  await button('合并到草稿').trigger('click');
  await flushPromises();
  expect(app.get(temp).text()).toContain('没能确认是否合并成功');
  await button('重试').trigger('click');
  await flushPromises();
  expect(app.get(temp).text()).toContain('另一端');
  await Promise.all([button('合并到草稿').trigger('click'), button('合并到草稿').trigger('click')]);
  await flushPromises();
  expect(app.find(temp).exists()).toBe(false);
  expect(patch).toHaveBeenCalledTimes(2);
  expect((await mock.api.getDraft(old.draft_id)).question).toBe('另一端\n新内容');
});

it('LAT-03 refuses to bind on read errors, and recognises a competing creation', async () => {
  const { app, mock } = await workspace.open();
  const create = mock.api.createBranchDraft;
  const command = vi.spyOn(mock.api, 'catalog');
  const read = vi.spyOn(mock.api, 'listBranchDrafts').mockRejectedValue(new Error('连接失败'));
  const createDraft = vi.spyOn(mock.api, 'createBranchDraft');
  await app.get(newSession).trigger('click');
  await app.get(temp + ' textarea').setValue('本页');
  await flushPromises();
  expect(app.get(temp).text()).toContain('重试');
  expect(createDraft).not.toHaveBeenCalled();
  read.mockRestore();
  createDraft.mockImplementationOnce(async (...args) => {
    const other = await create(...args);
    return mock.api.patchDraft(other.draft_id, { question: '抢先输入' }, other.draft_revision);
  });
  await app
    .get(temp)
    .findAll('button')
    .find((b) => b.text() === '重试')!
    .trigger('click');
  await flushPromises();
  expect(app.get(temp).text()).toContain('抢先输入');
  expect(command).toHaveBeenCalledTimes(1);
  await app
    .get(temp)
    .findAll('button')
    .find((b) => b.text() === '放弃输入')!
    .trigger('click');
  await flushPromises();
  expect(app.get<HTMLTextAreaElement>(composer).element.value).toBe('抢先输入');
});

it('LAT-03 keeps abandoned text in memory and never navigates on a late receipt', async () => {
  const { app, mock, router } = await workspace.open();
  const gate = deferred<void>();
  const original = mock.api.catalog;
  const command = vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return original(...args);
  });
  const create = vi.spyOn(mock.api, 'createBranchDraft');
  await app.get(newSession).trigger('click');
  await app.get(temp + ' textarea').setValue('本页临时内容');
  await app.get('#branch-row-b-raft-root').trigger('click');
  await flushPromises();
  gate.resolve();
  await flushPromises();
  expect(router.currentRoute.value.params.branchId).toBe('b-raft-root');
  expect(create).not.toHaveBeenCalled();
  expect(app.find(temp).exists()).toBe(false);
  await app.get(newSession).trigger('click');
  await flushPromises();
  expect(command).toHaveBeenCalledTimes(1);
  expect(app.get<HTMLTextAreaElement>(composer).element.value).toBe('本页临时内容');
});

it('LAT-07 blocks uploads, pasted files and focus changes until the draft is checked', async () => {
  const { app, mock, router } = await workspace.open();
  const store = useBranchStore();
  const gate = deferred<DraftRecord[]>();
  const file = new File(['test'], 'example.png', { type: 'image/png' });
  const create = vi.spyOn(mock.api, 'createBranchDraft');
  vi.spyOn(mock.api, 'listBranchDrafts').mockReturnValue(gate.promise);
  await router.push('/trees/tree-recursion/branches/b-tco');
  await flushPromises();
  const id = 'b-tco';
  expect(store.questionFilesLocked(id)).toBe(true);
  await app.get('textarea').trigger('paste', { clipboardData: { files: [file] } });
  await app.get('[data-testid="composer-toggle"]').trigger('click');
  await flushPromises();
  const attach = document.querySelector<HTMLButtonElement>('[data-testid="composer-attach-button"]')!;
  expect(attach.disabled).toBe(true);
  expect(store.enqueueQuestionFiles(id, [file]).acceptedCount).toBe(0);
  expect(store.toggleQuestionFocusAttachment(id, 'file')).toBe(false);
  expect(create).not.toHaveBeenCalled();
  gate.resolve([]);
  await flushPromises();
  expect(store.questionFilesLocked(id)).toBe(false);
  expect(attach.disabled).toBe(false);
});

it('LAT-07 recovers lost create and save receipts without duplicating the draft or the edit', async () => {
  const store = useBranchStore();
  const { api } = workspace.mock;
  const id = 'b-root';
  await store.loadBranch(id);
  const create = api.createBranchDraft;
  const edit = api.patchDraft;
  const creates = vi.spyOn(api, 'createBranchDraft').mockImplementationOnce(async (...args) => {
    await create(...args);
    throw responseError(0);
  });
  const edits = vi.spyOn(api, 'patchDraft').mockImplementationOnce(async (...args) => {
    await edit(...args);
    throw responseError(0);
  });
  store.setDraft(id, '保留输入');
  await store.flushQuestionDraftSync(id);
  const slot = store.getQuestionDraft(id);
  expect(creates).toHaveBeenCalledOnce();
  expect(edits).toHaveBeenCalledOnce();
  expect(slot.hasUnsyncedText).toBe(false);
  expect(slot.syncError).toBeNull();
  expect((await api.getDraft(slot.draftId!)).question).toBe('保留输入');
});

it('LAT-07 rechecks a late PATCH after another operation advanced the revision', async () => {
  const store = useBranchStore();
  const { api } = workspace.mock;
  const id = 'b-root';
  await store.loadBranch(id);
  store.setDraft(id, '原稿');
  await store.flushQuestionDraftSync(id);
  const slot = store.getQuestionDraft(id);
  const gate = deferred<void>();
  const original = api.patchDraft;
  vi.spyOn(api, 'patchDraft').mockImplementationOnce(async (...args) => {
    const saved = await original(...args);
    // Another device edits the draft, then an upload response updates only the revision.
    const changed = await original(saved.draft_id, { question: '远端改稿' }, saved.draft_revision);
    slot.draftRevision = changed.draft_revision;
    await gate.promise;
    return saved;
  });
  store.setDraft(id, '本地修改');
  const work = store.flushQuestionDraftSync(id);
  await flushPromises();
  gate.resolve();
  await work;
  expect(slot.hasUnsyncedText).toBe(true);
  expect(slot.question).toBe('本地修改');
  expect(slot.conflict?.question).toBe('远端改稿');
});

it('LAT-07 keeps unsaved input if a remote deletion wins the race with save', async () => {
  const store = useBranchStore();
  const id = 'b-root';
  await store.loadBranch(id);
  store.setDraft(id, '原稿');
  await store.flushQuestionDraftSync(id);
  const slot = store.getQuestionDraft(id);
  await workspace.mock.api.deleteDraft(slot.draftId!, slot.draftRevision);
  store.setDraft(id, '本地修改');
  await store.flushQuestionDraftSync(id);
  expect(slot.question).toBe('本地修改');
  expect(slot.conflict).toBeNull();
  expect(slot.hasUnsyncedText).toBe(true);
});

it('LAT-07 ignores a late save and stops automatic overwrite on a remote text change', async () => {
  const store = useBranchStore();
  const mock = workspace.mock;
  const id = 'b-root';
  mock.state.branches[id].harness_id = 'opencode';
  await store.loadBranch(id);
  const choice = { harnessId: 'codex', model: 'gpt-6-luna', effort: 'low' };
  store.setDraftTarget(id, choice);
  store.setDraft(id, '原文');
  await store.flushQuestionDraftSync(id);
  const slot = store.getQuestionDraft(id);
  const hold = deferred<DraftRecord>();
  const original = mock.api.patchDraft;
  const save = vi.spyOn(mock.api, 'patchDraft').mockReturnValueOnce(hold.promise);
  store.setDraft(id, '');
  const work = store.flushQuestionDraftSync(id);
  await flushPromises();
  const since = slot.dirtySince;
  store.setDraft(id, '继续编辑');
  expect(slot.dirtySince).toBe(since);
  hold.resolve(await original(...save.mock.calls[0]));
  await work;
  expect(slot.hasUnsyncedText).toBe(true);
  expect(slot.question).toBe('继续编辑');
  expect(slot.target).toEqual(choice);
  const remote = await original(
    slot.draftId!,
    { question: '新稿', harness_id: null, model: null, effort: null },
    slot.draftRevision,
  );
  await store.flushQuestionDraftSync(id);
  await nextTick();
  expect(slot.conflict?.question).toBe('新稿');
  expect(save).toHaveBeenCalledTimes(2);
  store.setDraft(id, '本地继续');
  await store.flushQuestionDraftSync(id);
  expect((await mock.api.getDraft(remote.draft_id)).question).toBe('新稿');
  store.resolveDraftConflict(id, false);
  expect(slot.question).toBe('新稿');
  expect(slot.target).toBeUndefined();
  expect(slot.dirtySince).toBeUndefined();
});

it('LAT-03 waits for Retry-After before reopening a rate-limited chat', async () => {
  const { app, mock } = await workspace.open();
  const command = vi.spyOn(mock.api, 'catalog').mockRejectedValueOnce(
    responseError(429, { code: 'RATE_LIMITED' }, '2'),
  );
  vi.useFakeTimers();
  try {
    await app.get(newSession).trigger('click');
    await vi.advanceTimersByTimeAsync(1900);
    expect(command).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(200);
    expect(command).toHaveBeenCalledTimes(2);
    expect(app.find(temp).exists()).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});
