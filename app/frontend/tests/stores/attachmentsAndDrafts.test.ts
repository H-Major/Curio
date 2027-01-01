import { workspacePinia } from '../workspaceAccount';
import { openChild } from '../openChild';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setActivePinia } from 'pinia';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { DEFAULT_MAX_FILE_BYTES } from '@/engine/attachmentRules';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';

function makeMockFile(name: string, sizeBytes: number, content = 'sample', type = 'text/plain'): File {
  const file = new File([content], name, { type });
  if (sizeBytes !== file.size) {
    Object.defineProperty(file, 'size', { value: sizeBytes });
  }
  return file;
}

async function waitUntil(cond: () => boolean, timeoutMs = 2500): Promise<void> {
  const start = performance.now();
  while (performance.now() - start < timeoutMs) {
    if (cond()) return;
    await new Promise((r) => setTimeout(r, 15));
  }
  throw new Error('waitUntil timed out');
}

describe('File handling stores & protocol integration (FE-FP-02/03/04/06/07/10/11/12/13)', () => {
  let mock: MockCurioServer;

  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(workspacePinia());
    mock = new MockCurioServer({
      persist: false,
      chunkIntervalMs: 4,
      prepareDelayMs: 25,
      uploadStepDelayMs: 4,
    });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    const branchStore = useBranchStore();
    useRunStore().setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));
    await useSettingsStore().init();
    await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
  });

  afterEach(() => {
    useRunStore().disposeWs();
    mock.clearAllTimers();
    setTransportForTest(null);
  });

  it('SW-07 移除最后一个引用或附件仍保存空稿的目标', async () => {
    const store = useBranchStore();
    const id = 'b-root';
    mock.state.branches[id].harness_id = 'opencode';
    await store.loadBranch(id);
    const choice = { harnessId: 'codex', model: 'gpt-6-luna', effort: 'low' };
    store.setDraftTarget(id, choice);
    const draft = store.getQuestionDraft(id);
    await store.flushQuestionDraftSync(id);
    expect((await mock.api.getDraft(draft.draftId!)).harness_id).toBe('codex');

    const file = (await mock.api.getBranchAttachments(id)).items[0].attachment_id;
    store.toggleQuestionFocusAttachment(id, file);
    await store.flushQuestionDraftSync(id);
    const saved = () => mock.api.getDraft(draft.draftId!);
    expect((await saved()).harness_id).toBe('codex');
    store.toggleQuestionFocusAttachment(id, file);
    await store.flushQuestionDraftSync(id);
    expect((await saved()).harness_id).toBe('codex');
    expect(draft.target).toEqual(choice);

    store.enqueueQuestionFiles(id, [makeMockFile('note.txt', 6)]);
    await waitUntil(() => draft.uploads[0]?.state === 'ready');
    expect((await saved()).harness_id).toBe('codex');
    await store.removeQuestionUpload(id, draft.uploads[0].uploadId);
    await store.flushQuestionDraftSync(id);
    expect((await saved()).harness_id).toBe('codex');
    expect(draft.target).toEqual(choice);
    store.setDraftTarget(id);
    await store.flushQuestionDraftSync(id);
    expect((await saved()).harness_id).toBeNull();
    expect(draft.target).toBeUndefined();
  });

  it('does not bump the draft revision twice when submitting and blurring together', async () => {
    const store = useBranchStore();
    const branch = (await useTreeStore().createTree('发送资料', 'codex')).root_branch.id;
    await store.loadBranch(branch);
    store.enqueueQuestionFiles(branch, [makeMockFile('read.txt', 6)]);
    await waitUntil(() => store.getQuestionDraft(branch).uploads[0]?.state === 'ready');
    const save = vi.spyOn(mock.api, 'patchDraft');
    store.setDraft(branch, '立即发送');
    await Promise.all([store.submitQuestion(branch), store.flushQuestionDraftSync(branch)]);
    expect(save).toHaveBeenCalledTimes(1);
    expect(store.getQuestionDraft(branch).uploads).toHaveLength(0);
  });

  it('accepts 10 files x 100 MiB without total limit and rejects 11th / >100 MiB (FE-FP-06)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const created = await treeStore.createTree('10x100MiB 测试树', 'codex');
    const bid = created.root_branch.id;
    await branchStore.loadBranch(bid);

    const tenLarge = Array.from({ length: 10 }, (_, i) =>
      makeMockFile(`large-${i + 1}.pdf`, DEFAULT_MAX_FILE_BYTES, 'x', 'application/pdf'),
    );
    const r1 = branchStore.enqueueQuestionFiles(bid, tenLarge);
    expect(r1.acceptedCount).toBe(10);
    expect(r1.rejected).toHaveLength(0);

    await waitUntil(() => {
      const slot = branchStore.getQuestionDraft(bid);
      return slot.uploads.length === 10 && slot.uploads.every((u) => u.state === 'ready');
    });

    // 第 11 份被拒绝，超 100 MiB 被拒绝
    const r2 = branchStore.enqueueQuestionFiles(bid, [
      makeMockFile('eleventh.txt', 100),
      makeMockFile('giant.pdf', DEFAULT_MAX_FILE_BYTES + 1, 'x', 'application/pdf'),
    ]);
    expect(r2.acceptedCount).toBe(0);
    expect(r2.rejected.map((r) => r.code)).toEqual(['TOO_MANY_FILES', 'FILE_TOO_LARGE']);
  });

  it('recovers draft text, focus, ready uploads and handles missing File handle on refresh (FE-FP-03)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const trees = await treeStore.fetchTrees();
    const rootId = trees[0].root_branch_id;
    await branchStore.loadBranch(rootId);

    branchStore.setDraft(rootId, '重启后仍应保留的草稿问题');
    await branchStore.flushQuestionDraftSync(rootId);

    // 上传 1 份成功 + 1 份失败
    branchStore.enqueueQuestionFiles(rootId, [
      makeMockFile('notes.md', 64, '# Notes\nline2'),
      makeMockFile('broken[损坏].txt', 32, 'corrupt'),
    ]);

    await waitUntil(() => {
      const ups = branchStore.getQuestionDraft(rootId).uploads;
      return (
        ups.length === 2 &&
        ups.some((u) => u.state === 'ready') &&
        ups.some((u) => u.state === 'failed')
      );
    });

    const readyAttId = branchStore
      .getQuestionDraft(rootId)
      .uploads.find((u) => u.state === 'ready')!.attachment!.attachment_id;
    branchStore.toggleQuestionFocusAttachment(rootId, readyAttId);
    await branchStore.flushQuestionDraftSync(rootId);

    // 模拟浏览器刷新：新建 Pinia 实例，重新加载分支与草稿
    useRunStore().disposeWs();
    setActivePinia(workspacePinia());
    setTransportForTest(mock);
    await useSettingsStore().init();
    const freshBranchStore = useBranchStore();
    await freshBranchStore.loadBranch(rootId);
    await waitUntil(() => freshBranchStore.getQuestionDraft(rootId).draftId !== null);

    const restored = freshBranchStore.getQuestionDraft(rootId);
    expect(restored.question).toBe('重启后仍应保留的草稿问题');
    expect(restored.focusAttachmentIds).toContain(readyAttId);
    const readyUp = restored.uploads.find((u) => u.state === 'ready');
    const failedUp = restored.uploads.find((u) => u.state === 'failed');
    expect(readyUp?.attachment?.attachment_id).toBe(readyAttId);
    // 刷新后失败项失去浏览器 File 句柄（UI 切为「重新选择」）
    expect(failedUp?.hasLocalFile).toBe(false);
  });

  it('enforces A1->A2(F)->A3(G), B from A1, C from A2(H), regeneration isolation, and 403 unauthorized denial (FE-FP-04)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();
    runStore.initWs();

    const created = await treeStore.createTree('隔离验证树', 'codex');
    const aId = created.root_branch.id;
    const searchAt = (id: string, turn = 0) => {
      const version = mock.state.branches[id].turns[turn].active_answer_version_id;
      if (!version) throw new Error('Expected a completed answer');
      return mock.state.versions[version].search_enabled;
    };
    await treeStore.loadTree(created.tree.id);
    await branchStore.loadBranch(aId);

    // A1: 无附件
    branchStore.setDraft(aId, '问题 A1');
    await branchStore.submitQuestion(aId);
    await waitUntil(() => branchStore.branchesById[aId]?.turns[0]?.answer_versions[0]?.status === 'completed');
    const a1Ver = branchStore.branchesById[aId].turns[0].answer_versions[0];
    expect(a1Ver.search_enabled).toBe(true);

    // A2: 附上 F
    branchStore.setDraft(aId, '问题 A2 附 F');
    branchStore.enqueueQuestionFiles(aId, [makeMockFile('F.txt', 24, 'TOKEN_F_ONLY')]);
    await waitUntil(() => branchStore.getQuestionDraft(aId).uploads[0]?.state === 'ready');
    const fId = branchStore.getQuestionDraft(aId).uploads[0].attachment!.attachment_id;
    await branchStore.submitQuestion(aId);
    await waitUntil(() => branchStore.branchesById[aId]?.turns[1]?.answer_versions[0]?.status === 'completed');
    const a2Ver = branchStore.branchesById[aId].turns[1].answer_versions[0];
    expect(a2Ver.search_enabled).toBe(true);

    // A3: 附上 G
    branchStore.setDraft(aId, '问题 A3 附 G');
    branchStore.enqueueQuestionFiles(aId, [makeMockFile('G.txt', 24, 'TOKEN_G_ONLY')]);
    await waitUntil(() => branchStore.getQuestionDraft(aId).uploads[0]?.state === 'ready');
    const gId = branchStore.getQuestionDraft(aId).uploads[0].attachment!.attachment_id;
    await branchStore.submitQuestion(aId);
    await waitUntil(() => branchStore.branchesById[aId]?.turns[2]?.answer_versions[0]?.status === 'completed');

    // BQ-07 只点名继承文件也保留，撤销重点不删除原件。
    const focusOnly = await openChild(aId, { kind: 'answer', message_version_id: a2Ver.id });
    expect(focusOnly.draftId).toBeNull();
    branchStore.toggleChildFocusAttachment(fId);
    branchStore.activateChild(null);
    await waitUntil(
      () => !!mock.state.drafts[focusOnly.draftId!]?.focus_attachment_ids.includes(fId),
    );
    expect(await mock.api.listChildDrafts(created.tree.id)).toHaveLength(1);
    const restored = await branchStore.resolveChild(aId, focusOnly.draftId!);
    branchStore.activateChild(restored);
    expect(restored?.focusAttachmentIds).toEqual([fId]);
    branchStore.toggleChildFocusAttachment(fId);
    branchStore.activateChild(null);
    await waitUntil(() => !mock.state.drafts[focusOnly.draftId!]);

    // 从 A1 划词创建 B（即使在 A3 之后创建，也不继承 F 和 G）
    const anchorA1 = {
      message_version_id: a1Ver.id,
      start_offset: 0,
      end_offset: 4,
      exact_text: a1Ver.normalized_text.slice(0, 4),
      prefix: '',
      suffix: '',
      normalization_version: 1,
    };
    await openChild(aId, anchorA1);
    branchStore.updateChild({ question: '分支 B 首问' });
    const resB = await branchStore.submitChild();
    expect(resB?.branchId).toBeTruthy();
    const bId = resB!.branchId;
    await waitUntil(() => {
      const b = mock.state.branches[bId];
      return Boolean(b && b.last_visible_status === 'completed');
    });

    const bMaterials = await mock.api.getBranchAttachments(bId);
    expect(bMaterials.items).toHaveLength(0);
    expect(searchAt(bId)).toBe(true);
    // B 越权访问 F 必须被 403 拒绝
    await expect(mock.api.getAttachmentContent(bId, fId)).rejects.toMatchObject({
      code: 'PERMISSION_DENIED',
    });

    // 从 A2 划词创建 C 并首问附 H：C 仅见 F 与 H，不含 G
    const anchorA2 = {
      message_version_id: a2Ver.id,
      start_offset: 0,
      end_offset: 4,
      exact_text: a2Ver.normalized_text.slice(0, 4),
      prefix: '',
      suffix: '',
      normalization_version: 1,
    };
    await openChild(aId, anchorA2);
    branchStore.updateChild({ question: '分支 C 首问附 H' });
    branchStore.enqueueChildFiles([makeMockFile('H.txt', 24, 'TOKEN_H_ONLY')]);
    await waitUntil(() => branchStore.childSession!.uploads[0]?.state === 'ready');
    const hId = branchStore.childSession!.uploads[0].attachment!.attachment_id;
    const resC = await branchStore.submitChild();
    const cId = resC!.branchId;
    await waitUntil(() => mock.state.branches[cId]?.last_visible_status === 'completed');

    const cMaterials = await mock.api.getBranchAttachments(cId);
    expect(searchAt(cId)).toBe(true);
    expect(cMaterials.items.map((i) => i.attachment_id).sort()).toEqual([fId, hId].sort());
    await expect(mock.api.getAttachmentContent(cId, gId)).rejects.toMatchObject({
      code: 'PERMISSION_DENIED',
    });

    // A3 仍仅见 F 与 G，不含 H
    const aMaterials = await mock.api.getBranchAttachments(aId);
    expect(aMaterials.items.map((i) => i.attachment_id).sort()).toEqual([fId, gId].sort());
    await expect(mock.api.getAttachmentContent(aId, hId)).rejects.toMatchObject({
      code: 'PERMISSION_DENIED',
    });

    // 当前设置决定重新生成的搜索权限，原问题的资料仍可读取。
    await treeStore.deleteBranch(cId);
    await branchStore.loadBranch(aId);
    const a2Question = branchStore.branchesById[aId].turns[1].question_message_id;
    await branchStore.regenerateTurn(aId, a2Question, a2Ver.id);
    await waitUntil(() => mock.state.branches[aId]?.last_visible_status === 'completed');
    const regenerated = mock.state.branches[aId].turns[1].active_answer_version_id!;
    expect(regenerated).not.toBe(a2Ver.id);
    expect(searchAt(aId, 1)).toBe(true);
    await useSettingsStore().setSearchEnabled(false);
    await branchStore.regenerateTurn(aId, a2Question, regenerated);
    await waitUntil(() => mock.state.branches[aId]?.last_visible_status === 'completed');
    const afterRegenA2 = await mock.api.getBranchAttachments(aId);
    expect(searchAt(aId, 1)).toBe(false);
    expect(mock.state.versions[a2Ver.id].search_enabled).toBe(true);
    expect(afterRegenA2.items.map((i) => i.attachment_id)).toEqual([fId]);

    // 删除保护子树 B 后重生成 A1：A1 可见为空
    await useSettingsStore().setSearchEnabled(true);
    await treeStore.deleteBranch(bId);
    await branchStore.loadBranch(aId);
    await branchStore.regenerateTurn(aId, branchStore.branchesById[aId].turns[0].question_message_id, a1Ver.id);
    await waitUntil(() => mock.state.branches[aId]?.last_visible_status === 'completed');
    const afterRegenA1 = await mock.api.getBranchAttachments(aId);
    expect(searchAt(aId)).toBe(true);
    expect(afterRegenA1.items).toHaveLength(0);
  }, 15000);

  it('handles upload cancel/retry, upload response loss, 409 draft conflict, submit response loss idempotency, and retry snapshot reuse (FE-FP-07/11)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();
    runStore.initWs();

    const created = await treeStore.createTree('并发恢复树', 'codex');
    const bid = created.root_branch.id;
    await branchStore.loadBranch(bid);

    // 1. 上传响应丢失：对账后识别服务端已 ready，不重传
    mock.dropNextUploadResponseAfterReady();
    branchStore.enqueueQuestionFiles(bid, [makeMockFile('drop-res.txt', 20, 'hello')]);
    await waitUntil(() => branchStore.getQuestionDraft(bid).uploads[0]?.state === 'ready');
    const readyId = branchStore.getQuestionDraft(bid).uploads[0].attachment!.attachment_id;
    expect(readyId).toBeTruthy();

    // 2. 并发上传 1 份失败 + 1 份取消：失败后重试至就绪
    mock.failNextUpload('STORAGE_FULL');
    branchStore.enqueueQuestionFiles(bid, [
      makeMockFile('retry-me.txt', 20, 'retry content'),
      makeMockFile('cancel-me.txt', 20, 'cancel content'),
    ]);
    await waitUntil(() => branchStore.getQuestionDraft(bid).uploads.some((u) => u.state === 'failed'));
    const cancelItem = branchStore.getQuestionDraft(bid).uploads.find((u) => u.name === 'cancel-me.txt');
    if (cancelItem) {
      await branchStore.removeQuestionUpload(bid, cancelItem.uploadId);
    }
    const failedItem = branchStore.getQuestionDraft(bid).uploads.find((u) => u.state === 'failed')!;
    await branchStore.retryQuestionUpload(bid, failedItem.uploadId);
    await waitUntil(() => {
      const ups = branchStore.getQuestionDraft(bid).uploads;
      return ups.length === 2 && ups.every((u) => u.state === 'ready');
    });

    // 3. 模拟 409 DRAFT_CONFLICT：服务端 revision 提前递增，本地未同步文本被保留不覆盖
    const draftId = branchStore.getQuestionDraft(bid).draftId!;
    mock.state.drafts[draftId].draft_revision += 2;
    branchStore.setDraft(bid, '本地未同步的新输入 [失败]');
    await branchStore.flushQuestionDraftSync(bid);
    expect(branchStore.getDraft(bid)).toBe('本地未同步的新输入 [失败]');
    expect(branchStore.getQuestionDraft(bid).draftRevision).toBe(mock.state.drafts[draftId].draft_revision);

    // 4. 丢失附件提问的回执时，回查不再次消费已绑定的附件。
    await useSettingsStore().setSearchEnabled(false);
    mock.dropNextSubmitResponseAfterAccept();
    await branchStore.submitQuestion(bid);
    expect(branchStore.commands[bid]).toBeUndefined();
    expect(mock.state.branches[bid].turns).toHaveLength(1);
    const turn = mock.state.branches[bid].turns[0];

    // 等待模拟失败，再原样重试：复用冻结快照不重传
    await waitUntil(() => mock.state.branches[bid].last_visible_status === 'failed');
    const failedRunId = mock.state.versions[turn.active_answer_version_id!].run_id!;
    await useSettingsStore().setSearchEnabled(true);
    const retry = mock.api.retryRun;
    const resent = vi.spyOn(mock.api, 'retryRun').mockImplementationOnce(async (...args) => {
      await retry(...args);
      throw new Error('原样重试回执丢失');
    });
    await branchStore.retryRun(bid, failedRunId);
    expect(resent).toHaveBeenCalledTimes(1);
    await waitUntil(() => mock.state.branches[bid].last_visible_status === 'completed');

    const refreshed = await mock.api.getBranch(bid);
    expect(refreshed.turns).toHaveLength(1);
    expect(refreshed.turns[0].question_files?.attachments).toHaveLength(2);
    expect(refreshed.turns[0].answer_versions.map((v) => v.search_enabled)).toEqual([false, false]);
  });

  it('FE-FP-11 搜索失败后关闭搜索，重试仍可读取继承资料', async () => {
    const branches = useBranchStore();
    const id = 'b-root';
    useRunStore().initWs();
    await useTreeStore().loadTree('tree-recursion');
    await branches.loadBranch(id);
    branches.setDraft(id, '[读取] 示例代码并查询公开文档 [断网]');
    await branches.submitQuestion(id);
    await waitUntil(() => mock.state.branches[id].last_visible_status === 'failed');
    const turn = mock.state.branches[id].turns.at(-1)!;
    const failed = mock.state.versions[turn.active_answer_version_id!];
    expect(failed.error?.code).toBe('SEARCH_UNAVAILABLE');
    expect(failed.search_enabled).toBe(true);

    mock.state.settings.search_enabled = false;
    await branches.retryRun(id, failed.run_id!);
    await waitUntil(() => mock.state.branches[id].last_visible_status === 'completed');
    const retried = mock.state.versions[turn.active_answer_version_id!];
    expect(retried.search_enabled).toBe(false);
    expect(retried.raw_text).toContain('#ct-file/');
    expect(failed.search_enabled).toBe(true);
  });

  it('manages child draft lifecycle: open creates no draft, explicit discard deletes only this draft, preparing failure retains draft & attachments (FE-FP-02/10)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const trees = await treeStore.fetchTrees();
    const rootId = trees[0].root_branch_id;
    await treeStore.loadTree(trees[0].id);
    await branchStore.loadBranch(rootId);
    const turn0 = branchStore.branchesById[rootId].turns[0];
    const ver = turn0.answer_versions.find((v) => v.id === turn0.active_answer_version_id)!;

    const anchor1 = {
      message_version_id: ver.id,
      start_offset: 0,
      end_offset: 4,
      exact_text: ver.normalized_text.slice(0, 4),
      prefix: '',
      suffix: '',
      normalization_version: 1,
    };
    const anchor2 = {
      message_version_id: ver.id,
      start_offset: 5,
      end_offset: 9,
      exact_text: ver.normalized_text.slice(5, 9),
      prefix: '',
      suffix: '',
      normalization_version: 1,
    };

    // 仅打开首问不建草稿
    await openChild(rootId, anchor1);
    expect(branchStore.childSession!.draftId).toBeNull();
    expect(Object.keys(mock.state.drafts)).toHaveLength(0);

    // 选区 1 输入 + 传文件
    branchStore.updateChild({ question: '子草稿1 [超限]' });
    branchStore.enqueueChildFiles([makeMockFile('c1.txt', 16, 'child 1')]);
    await waitUntil(() => branchStore.childSession!.uploads[0]?.state === 'ready');
    await branchStore.flushChildDraftSync();

    // 准备失败保留首问页内的选文、草稿与附件，不建空节点
    const prevBranchCount = Object.keys(mock.state.branches).length;
    const failedRes = await branchStore.submitChild();
    expect(failedRes).toBeNull();
    expect(Object.keys(mock.state.branches)).toHaveLength(prevBranchCount);
    expect(branchStore.childSession!.question).toBe('子草稿1 [超限]');
    expect(branchStore.childSession!.uploads[0]?.state).toBe('ready');

    // 显式丢弃后不保留草稿
    const cancelled1 = await branchStore.discardChild();
    expect(cancelled1).toBe(true);
    expect(branchStore.childSession).toBeNull();
    expect(await mock.api.listBranchDrafts(rootId)).toHaveLength(0);

    // 选区 2 保存草稿后重启能恢复准备进度
    await openChild(rootId, anchor2);
    branchStore.updateChild({ question: '子草稿2' });
    await branchStore.flushChildDraftSync();
    expect(await mock.api.listBranchDrafts(rootId)).toHaveLength(1);

    const saved = (await mock.api.listBranchDrafts(rootId))[0];
    setActivePinia(workspacePinia());
    setTransportForTest(mock);
    const restored = useBranchStore();
    mock.state.drafts[saved.draft_id].preparing_request_id = 'req-resume-test';
    restored.activateChild(await restored.resolveChild(rootId, saved.draft_id));
    expect(restored.childSession?.status).toBe('preparing');
    expect(restored.childSession?.requestId).toBe('req-resume-test');
    restored.resetAll();
    mock.state.drafts[saved.draft_id].preparing_request_id = null;
    restored.activateChild(await restored.resolveChild(rootId, saved.draft_id));
    const cancelled2 = await restored.discardChild();
    expect(cancelled2).toBe(true);
    expect(await mock.api.listBranchDrafts(rootId)).toHaveLength(0);
  });

  it('handles missing blobs, disabled file capability, export metadata, and account backup restore (FE-FP-12/13)', async () => {
    let settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    let branchStore = useBranchStore();

    const trees = await treeStore.fetchTrees();
    const treeId = trees[0].id;
    const rootId = trees[0].root_branch_id;
    await treeStore.loadTree(treeId);
    await branchStore.loadBranch(rootId);

    // 标记种子附件缺失：available_count 减少且不计数，预览返回 410
    const beforeMat = await mock.api.getBranchAttachments(rootId);
    expect(beforeMat.available_count).toBe(2);
    const firstAttId = beforeMat.items[0].attachment_id;
    mock.setBlobAvailability(firstAttId, 'missing');
    const afterMat = await mock.api.getBranchAttachments(rootId);
    expect(afterMat.available_count).toBe(1);
    expect(afterMat.items.find((i) => i.attachment_id === firstAttId)?.availability).toBe('missing');
    await expect(mock.api.getAttachmentContent(rootId, firstAttId)).rejects.toMatchObject({
      code: 'ATTACHMENT_MISSING',
    });

    // 项目导出为 export_version=4，仅含元数据不含原件字节
    const exported = await useProjectStore().exportProject(treeStore.summaries[treeId].project_id);
    expect(exported.export_version).toBe(4);
    expect(
      exported.trees
        .find((t) => t.id === treeId)!
        .branches[0].versions?.some((v) => v.role === 'user' && v.question_files),
    ).toBe(true);
    expect(JSON.stringify(exported)).not.toContain('def factorial_tail');

    // 创建含附件与草稿的 bundle_v2 备份
    branchStore.setDraft(rootId, '备份里的草稿');
    await branchStore.flushQuestionDraftSync(rootId);
    const v2Backup = await settingsStore.createBackup();
    expect(v2Backup.format).toBe('bundle_v2');
    expect(v2Backup.attachment_count).toBeGreaterThanOrEqual(2);
    expect(v2Backup.missing_count).toBe(1);

    // 恢复本人 bundle_v2 备份：草稿与附件均恢复
    await settingsStore.restoreBackup(v2Backup.id);
    branchStore.resetAll();
    // App reloads on restore. A previous library's token and access scope are invalid.
    await expect(mock.api.syncBranch(rootId, { mode: 'tail' })).rejects.toMatchObject({
      code: 'LIBRARY_CHANGED',
    });
    useRunStore().disposeWs();
    useProjectStore().dispose();
    setActivePinia(workspacePinia());
    setTransportForTest(mock);
    await useProjectStore().refresh();
    settingsStore = useSettingsStore();
    await settingsStore.init();
    branchStore = useBranchStore();
    await branchStore.loadBranch(rootId);
    await waitUntil(() => branchStore.getQuestionDraft(rootId).question === '备份里的草稿');
    const restoredMats = await mock.api.getBranchAttachments(rootId);
    expect(restoredMats.items).toHaveLength(2);

    // 后端未提供 files 能力时，关闭上传入口仍允许纯文本提问
    mock.setFilesCapability(undefined);
    await settingsStore.recheckConnection();
    expect(settingsStore.filesCapability?.enabled ?? false).toBe(false);
    branchStore.setDraft(rootId, '无文件能力时的纯文本提问');
    await branchStore.submitQuestion(rootId);
    expect(mock.state.branches[rootId].turns.at(-1)?.question_text).toBe('无文件能力时的纯文本提问');
  });
});
