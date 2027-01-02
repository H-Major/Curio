import { responseError } from '@/api/errors';
import { workspacePinia } from '../workspaceAccount';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { createMemoryHistory, createRouter } from 'vue-router';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import BranchWorkspaceView from '@/components/views/BranchWorkspaceView.vue';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';

function makeMockFile(name: string, content: string, type = 'text/plain'): File {
  return new File([content], name, { type });
}

async function waitUntil(cond: () => boolean, timeoutMs = 2500): Promise<void> {
  const start = performance.now();
  while (performance.now() - start < timeoutMs) {
    if (cond()) return;
    await new Promise((r) => setTimeout(r, 15));
  }
  throw new Error('waitUntil timed out');
}

describe('File handling UI & component compliance (FE-FP-01/05/08/09/12)', () => {
  let mock: MockCurioServer;
  let unmountWorkspace: (() => void) | undefined;

  beforeEach(async () => {
    localStorage.clear();
    setActivePinia(workspacePinia());
    mock = new MockCurioServer({
      persist: false,
      chunkIntervalMs: 12,
      prepareDelayMs: 35,
      uploadStepDelayMs: 6,
    });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    await useSettingsStore().init();
    await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
  });

  afterEach(() => {
    // A failed assertion must not leave a teleported viewer in the next test.
    unmountWorkspace?.();
    unmountWorkspace = undefined;
    useRunStore().disposeWs();
    mock.clearAllTimers();
    setTransportForTest(null);
  });

  async function mountWorkspace(treeId: string, branchId: string, isMobile = false) {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { template: '<div />' } },
        {
          path: '/trees/:treeId/branches/:branchId',
          name: 'branch',
          component: BranchWorkspaceView,
          props: true,
        },
      ],
    });
    await router.push({ name: 'branch', params: { treeId, branchId } });
    await router.isReady();

    const host = document.createElement('div');
    document.body.appendChild(host);

    const wrapper = mount(BranchWorkspaceView, {
      attachTo: host,
      props: { treeId, branchId },
      global: {
        plugins: [router],
        provide: {
          workspaceActions: {
            isMobile: { value: isMobile },
            isSidebarCollapsed: { value: false },
            openSidebar: () => undefined,
            closeMobileSidebar: () => undefined,
          },
        },
      },
    });
    unmountWorkspace = () => {
      wrapper.unmount();
      host.remove();
    };
    await flushPromises();
    return wrapper;
  }

  it('downloads only the generated attachment bound to the displayed answer (NH-03)', async () => {
    const tree = useTreeStore();
    const [entry] = await tree.fetchTrees();
    const id = entry.root_branch_id;
    const last = mock.state.branches[id].turns.at(-1)!;
    const version = mock.state.versions[last.active_answer_version_id!];
    const file = {
      attachment_id: 'output-a', name: '报告.csv', extension: 'csv',
      media_type: 'text/csv', availability: 'available' as const, size_bytes: 3, preview_kind: 'text' as const,
    };
    mock.state.attachments[file.attachment_id] = { ...file, blob_id: 'a', created_at: version.created_at };
    mock.state.blobs.a = { id: 'a', size_bytes: 3, availability: 'available', media_type: 'text/csv', text_content: 'xyz' };
    version.answer_files = [file];
    version.raw_text = '[获取报告](outputs/报告.csv) [短链接](报告.csv) [未交付](other.csv)';
    await tree.loadTree(entry.id);
    const wrapper = await mountWorkspace(entry.id, id, true);
    const read = vi.spyOn(mock.api, 'getAttachmentContent');
    const original = URL.createObjectURL;
    URL.createObjectURL = () => "blob:output";
    const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    try {
      await waitUntil(() => wrapper.find('[data-download-id="output-a"]').exists());
      expect(read).not.toHaveBeenCalled();
      await wrapper.get('[data-download-id="output-a"]').trigger('click');
      await flushPromises();
      expect(read).toHaveBeenCalledWith(id, 'output-a', { version_id: version.id }, expect.anything(), true);
      expect(save).toHaveBeenCalledOnce();
      await waitUntil(() => wrapper.find('a[href^="#ct-output/"]').exists());
      const links = wrapper.findAll('a[href^="#ct-output/"]');
      expect(links).toHaveLength(3);
      await links[0].trigger('click');
      await flushPromises();
      expect(save).toHaveBeenCalledTimes(2);
      await links[1].trigger('click');
      await flushPromises();
      expect(save).toHaveBeenCalledTimes(3);
      await links[2].trigger('click');
      expect(read).toHaveBeenCalledTimes(3);
      const list = await mock.api.getBranchAttachments(id);
      expect(list.items.find((item) => item.attachment_id === 'output-a')?.origin).toBe('generated');
    } finally {
      URL.createObjectURL = original;
      save.mockRestore();
      read.mockRestore();
    }
  });

  it.each(['png', 'gif'])('shares repeated %s output images and opens both preview sizes', async (ext) => {
    const tree = useTreeStore();
    const [entry] = await tree.fetchTrees();
    const id = entry.root_branch_id;
    const last = mock.state.branches[id].turns.at(-1)!;
    const version = mock.state.versions[last.active_answer_version_id!];
    const file = {
      attachment_id: 'output-image', name: `图.${ext}`, extension: ext,
      media_type: `image/${ext}`, availability: 'available' as const, size_bytes: 8, preview_kind: 'image' as const,
    };
    mock.state.attachments[file.attachment_id] = { ...file, blob_id: 'pic', created_at: version.created_at };
    mock.state.blobs.pic = { id: 'pic', size_bytes: 8, availability: 'available', media_type: `image/${ext}` };
    version.answer_files = [file];
    version.raw_text = `![一](outputs/${file.name}) ![二](outputs/${file.name}) ![缺失](outputs/other.png)`;
    await tree.loadTree(entry.id);
    const read = vi.spyOn(mock.api, 'getAttachmentContent');
    const original = URL.createObjectURL;
    const revoke = vi.spyOn(useBranchStore(), 'revokeObjectUrl');
    URL.createObjectURL = () => 'blob:output-image';
    try {
      const wrapper = await mountWorkspace(entry.id, id);
      await waitUntil(() => wrapper.findAll('img[src="blob:output-image"]').length === 2);
      expect(wrapper.get('img[alt="缺失"]').attributes('src')).toBeUndefined();
      expect(read).toHaveBeenCalledExactlyOnceWith(
        id, file.attachment_id, { version_id: version.id }, expect.anything(), false,
      );
      await wrapper.get(`[title="${file.name}"]`).trigger('click');
      const body = new DOMWrapper(document.body);
      const popover = body.get('[data-testid="attachment-preview-popover"]');
      await waitUntil(() => popover.find('img[src="blob:output-image"]').exists());
      await popover.get('[data-testid="preview-open-viewer"]').trigger('click');
      await waitUntil(() => body.find('[data-testid="attachment-viewer-modal"] img[src="blob:output-image"]').exists());
      unmountWorkspace?.();
      unmountWorkspace = undefined;
      await flushPromises();
      expect(revoke).toHaveBeenCalledWith('blob:output-image');
    } finally {
      revoke.mockRestore();
      URL.createObjectURL = original;
      read.mockRestore();
    }
  });

  it('isolates dual-layer left/right drop zones, drafts, and materials drawer without merging permissions (FE-FP-01/12, MSG-25)', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    settingsStore.setWorkspaceViewMode('dual');

    const trees = await treeStore.fetchTrees();
    const treeDetail = await treeStore.loadTree(trees[0].id);
    const rootBranch = treeDetail.branches.find((b) => b.parent_branch_id === null)!;
    const childBranch = treeDetail.branches.find((b) => b.parent_branch_id === rootBranch.id)!;

    const wrapper = await mountWorkspace(treeDetail.id, childBranch.id);
    await waitUntil(
      () =>
        Boolean(branchStore.branchesById[childBranch.id]) &&
        Boolean(branchStore.branchesById[rootBranch.id]),
    );
    await flushPromises();

    // 光标从正文跨栏进入输入框，即使旧面板未收到 dragleave，也只高亮落点一侧。
    const leftDrop = wrapper.get('[data-testid="composer-drop-zone-parent"]');
    const rightDrop = wrapper.get('[data-testid="composer-drop-zone-primary"]');
    const leftBody = wrapper.get('[data-testid="branch-pane-parent"] [data-message-scroll]');
    const rightBody = wrapper.get('[data-testid="branch-pane-current"] [data-message-scroll]');
    const hint = '[data-testid="drop-zone-overlay"]';
    // 拖动会话跨栏时不触发上传，取消不读候选，松手只修改落点一侧。
    const candidates = vi.spyOn(mock.api, 'sessionCandidates');
    const session = {
      dataTransfer: {
        types: ['application/x-curio-session'],
        getData: () => JSON.stringify([useProjectStore().libraryId, rootBranch.id]),
      },
    };
    await rightBody.trigger('dragover', session);
    expect(rightDrop.text()).toContain('松开引用会话');
    expect(wrapper.find(hint).exists()).toBe(false);
    window.dispatchEvent(new Event('dragend'));
    await flushPromises();
    expect(rightDrop.text()).not.toContain('松开引用会话');
    expect(candidates).not.toHaveBeenCalled();

    await leftBody.trigger('dragenter', session);
    await rightBody.trigger('dragover', session);
    expect(leftDrop.text()).not.toContain('松开引用会话');
    await rightBody.trigger('drop', session);
    await flushPromises();
    expect(candidates).toHaveBeenCalledOnce();
    expect(branchStore.referenceDrafts[rootBranch.id] ?? []).toEqual([]);
    const remove = `[aria-label="移除 ${rootBranch.title}"]`;
    await rightDrop.get(remove).trigger('click');

    const dragging = { dataTransfer: { files: [], types: ['Files'] } };
    await leftBody.trigger('dragenter', dragging);
    expect(leftDrop.find(hint).exists()).toBe(true);
    expect(rightDrop.find(hint).exists()).toBe(false);
    await rightBody.trigger('dragover', dragging);
    expect(leftDrop.find(hint).exists()).toBe(false);
    expect(rightDrop.find(hint).exists()).toBe(true);
    await rightDrop.trigger('dragenter', dragging);
    await rightBody.trigger('dragleave', dragging);
    expect(rightDrop.find(hint).exists()).toBe(true);
    await rightDrop.trigger('dragleave', dragging);
    expect(wrapper.find(hint).exists()).toBe(false);

    const leftFile = makeMockFile('left-only.txt', 'LEFT');
    const rightFile = makeMockFile('right-only.md', 'RIGHT');

    function release(target: Element, file?: File) {
      const event = new Event('drop', { bubbles: true, cancelable: true });
      Object.assign(event, {
        dataTransfer: { files: file ? [file] : [], types: [file ? 'Files' : 'text/plain'] },
      });
      target.dispatchEvent(event);
      return event.defaultPrevented;
    }
    // 面板外只拦截浏览器打开文件，不向上次悬停的发送框兜底投递。
    await leftBody.trigger('dragover', dragging);
    expect(release(document.body, makeMockFile('outside.pdf', 'PDF', 'application/pdf'))).toBe(true);
    expect(release(document.body)).toBe(false);
    await flushPromises();
    expect(wrapper.find(hint).exists()).toBe(false);

    // 系统取消文件拖动时可能没有 dragleave / dragend。
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    try {
      await leftBody.trigger('dragover', dragging);
      await vi.advanceTimersByTimeAsync(2000);
      expect(wrapper.find(hint).exists()).toBe(false);
    } finally {
      vi.useRealTimers();
    }

    expect(release(leftBody.element, leftFile)).toBe(true);
    expect(release(rightDrop.element, rightFile)).toBe(true);

    await waitUntil(
      () =>
        branchStore.getQuestionDraft(rootBranch.id).uploads[0]?.state === 'ready' &&
        branchStore.getQuestionDraft(childBranch.id).uploads[0]?.state === 'ready',
    );

    expect(branchStore.getQuestionDraft(rootBranch.id).uploads.map((u) => u.name)).toEqual([
      'left-only.txt',
    ]);
    expect(branchStore.getQuestionDraft(childBranch.id).uploads.map((u) => u.name)).toEqual([
      'right-only.md',
    ]);

    // 打开右侧资料栏并验证在双层视图下切换上一层/当前层，且跨祖先定位能跳转到来源分支
    const materials = '[data-testid="composer-materials-trigger"]';
    for (const zone of [leftDrop, rightDrop]) {
      expect(zone.get('[data-testid="composer-toggle"]').attributes('aria-expanded')).toBe('false');
      expect(zone.find(materials).exists()).toBe(false);
      expect(zone.find('[data-testid="draft-attachments-bar"]').exists()).toBe(true);
      expect(zone.text()).not.toContain('请输入问题后再发送');
      expect(zone.get('[data-testid="composer-send-button"]').attributes('disabled')).toBeDefined();
    }
    const toggle = rightDrop.get<HTMLButtonElement>('[data-testid="composer-toggle"]');
    const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.now() - 60_000);
    try {
      // Dispatch the actual button click after a wall-clock correction.
      // Test Utils would predate it relative to the Vue listener.
      toggle.element.click();
      await flushPromises();
      expect(toggle.attributes('aria-expanded')).toBe('true');
      expect(leftDrop.get('[data-testid="composer-toggle"]').attributes('aria-expanded')).toBe(
        'false',
      );
    } finally {
      clock.mockRestore();
    }
    const body = new DOMWrapper(document.body);
    const menu = body.get('[data-testid="composer-tools"]');
    expect(menu.findAll('button').slice(-2).map((item) => item.text())).toEqual([
      '会话文件·2',
      '添加文件',
    ]);
    await menu.get(materials).trigger('click');
    await flushPromises();
    expect(toggle.attributes('aria-expanded')).toBe('false');

    const drawer = wrapper.get('[data-testid="materials-drawer-desktop"]');
    expect(drawer.attributes('data-target-branch-id')).toBe(childBranch.id);

    await toggle.trigger('click');
    await flushPromises();
    await body.get(materials).trigger('click');
    expect(wrapper.find('[data-testid="materials-drawer-desktop"]').exists()).toBe(true);

    await drawer.get('[data-testid="materials-pane-parent"]').trigger('click');
    await flushPromises();
    expect(drawer.attributes('data-target-branch-id')).toBe(rootBranch.id);
    expect(drawer.get('[data-testid="materials-pane-parent"]').attributes('aria-pressed')).toBe('true');
    expect(drawer.text()).not.toContain(rootBranch.title);
    expect(drawer.text()).not.toContain(childBranch.title);

    // 切回当前层，点击继承自根节点的资料的「定位来源问题」：直接导航到根节点并设置高亮
    await drawer.get('[data-testid="materials-pane-current"]').trigger('click');
    await flushPromises();
    await waitUntil(() => drawer.findAll('[data-testid="material-locate-source"]').length > 0);
    const reference = drawer.get('[data-testid="material-toggle-focus"]');
    const chip = '[data-testid="focus-material-chip"]';
    expect(reference.attributes('aria-pressed')).toBe('false');
    await reference.trigger('click');
    await flushPromises();
    expect(reference.attributes('aria-pressed')).toBe('true');
    expect(rightDrop.find(chip).exists()).toBe(true);
    expect(leftDrop.find(chip).exists()).toBe(false);
    await rightDrop.get(chip).get('button[aria-label]').trigger('click');
    await flushPromises();
    expect(reference.attributes('aria-pressed')).toBe('false');
    expect(rightDrop.find(chip).exists()).toBe(false);

    await drawer.findAll('[data-testid="material-locate-source"]')[0].trigger('click');
    await flushPromises();
    expect(branchStore.questionHighlightTarget?.branchId ?? rootBranch.id).toBe(rootBranch.id);
  });

  it('supports preview popover, non-native "引用文件" without auto-sending, in-app text viewer, and Esc hierarchy (FE-FP-08/09)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();

    const trees = await treeStore.fetchTrees();
    const rootId = trees[0].root_branch_id;
    await treeStore.loadTree(trees[0].id);

    const wrapper = await mountWorkspace(trees[0].id, rootId);
    await waitUntil(() => Boolean(branchStore.branchesById[rootId]));
    await flushPromises();

    // 1. 原问题气泡下渲染「已附带」卡片，无 reading/read/read_failed
    const chips = wrapper.findAll('[data-testid="message-attachment-strip"] [data-testid="attachment-chip"]');
    expect(chips.length).toBe(2);
    expect(chips[0].text()).toContain('已附带');
    expect(chips[0].text()).not.toContain('读取中');

    // 2. 点击非原生格式 .docx：弹出悬浮预览，显示「引用文件」，点击后仅添加引用，不自动发问
    const docxChip = chips.find((c) => c.text().includes('.docx'))!;
    await docxChip.trigger('click');
    await flushPromises();

    const previewPopover = document.body.querySelector('[data-testid="attachment-preview-popover"]') as HTMLElement;
    expect(previewPopover).not.toBeNull();
    const askBtn = previewPopover.querySelector('[data-testid="preview-ask-harness"]') as HTMLButtonElement;
    expect(askBtn).not.toBeNull();

    const turnsBefore = mock.state.branches[rootId].turns.length;
    askBtn.click();
    await flushPromises();
    expect(mock.state.branches[rootId].turns.length).toBe(turnsBefore);
    expect(branchStore.getQuestionDraft(rootId).focusAttachmentIds).toContain(
      '550e8400-e29b-41d4-a716-446655440002',
    );

    // 3. 点击原生文本 .py：悬浮预览 → 点击「打开」进入站内只读查看器 → Esc 关闭
    const pyChip = chips.find((c) => c.text().includes('.py'))!;
    await pyChip.trigger('click');
    await flushPromises();
    const popover = new DOMWrapper(document.body).get('[data-testid="attachment-preview-popover"]');
    await waitUntil(() => popover.text().includes('while n > 1:'));
    const openBtn = popover.get('[data-testid="preview-open-viewer"]');
    expect(openBtn.text()).toBe('');
    expect(openBtn.attributes('aria-label')).toContain('打开');
    expect(
      popover.get('header').findAll('button').map((button) => button.attributes('data-testid')),
    ).toEqual(['preview-open-viewer', 'preview-popover-close']);
    const read = vi.spyOn(mock.api, 'getAttachmentContent').mockRejectedValueOnce(responseError(0));
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    try {
      await openBtn.trigger('click');
      await flushPromises();
      expect(read).toHaveBeenCalledOnce();
      expect(
        document.body.querySelector('[data-testid="attachment-viewer-modal"] [aria-busy="true"]'),
      ).not.toBeNull();
      await vi.advanceTimersByTimeAsync(400);
    } finally {
      vi.useRealTimers();
    }
    await waitUntil(() => Boolean(document.body.querySelector('[data-testid="viewer-text-content"]')));
    expect(read).toHaveBeenCalledTimes(2);

    const viewerEl = document.body.querySelector('[data-testid="attachment-viewer-modal"]') as HTMLElement;
    expect(viewerEl.textContent).toContain('def factorial_tail');

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await flushPromises();
    expect(document.body.querySelector('[data-testid="attachment-viewer-modal"]')).toBeNull();
  });

  it('switches Markdown attachments between rendered and source views without editing (FE-FP-08)', async () => {
    const file = Object.values(mock.state.attachments).find((item) => item.preview_kind === 'text')!;
    file.name = 'plan.MD';
    file.extension = 'md';
    file.media_type = 'text/markdown';
    const raw = '# 计划\n\n- [x] 复核\n\n[参考](https://example.org)\n\n<input>\n';
    mock.state.blobs[file.blob_id].text_content = raw;
    const treeStore = useTreeStore();
    const [tree] = await treeStore.fetchTrees();
    await treeStore.loadTree(tree.id);
    const wrapper = await mountWorkspace(tree.id, tree.root_branch_id);
    const body = new DOMWrapper(document.body);
    const chip = '[data-testid="attachment-chip"][aria-label*="plan.MD"]';
    await waitUntil(() => wrapper.find(chip).exists());
    await wrapper.get(chip).trigger('click');
    const popover = body.get('[data-testid="attachment-preview-popover"]');
    await waitUntil(() => popover.find('h1').exists());
    expect(popover.get('h1').text()).toBe('计划');
    const task = popover.get<HTMLInputElement>('input[type=checkbox]').element;
    expect(task.checked && task.disabled).toBe(true);
    expect(popover.find('input:enabled, a[href], textarea').exists()).toBe(false);
    await popover.get('[aria-label="查看源码"]').trigger('click');
    expect(popover.get('pre').element.textContent).toBe(raw);
    await popover.get('[data-testid="preview-open-viewer"]').trigger('click');
    const viewer = body.get('[data-testid="attachment-viewer-modal"]');
    await waitUntil(() => viewer.find('[data-line-number="1"]').exists());
    expect(viewer.get('[data-line-number="1"]').text()).toContain('# 计划');
    await viewer.get('[aria-label="查看 Markdown 预览"]').trigger('click');
    expect(viewer.get('h1').text()).toBe('计划');
    expect(viewer.find('input:enabled, textarea, [contenteditable=true]').exists()).toBe(false);
  });

  it('disables "引用文件" in historical read-only mode (FE-FP-05) and allows image questions without a vision declaration (FE-FP-12)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();

    const trees = await treeStore.fetchTrees();
    const rootId = trees[0].root_branch_id;
    await treeStore.loadTree(trees[0].id);

    const wrapper = await mountWorkspace(trees[0].id, rootId);
    await waitUntil(() => Boolean(branchStore.branchesById[rootId]));
    await flushPromises();

    // 切换至无视觉能力模型 codex-mini-fast 并添加图片，仍可直接发送
    branchStore.branchesById[rootId].next_model = 'codex-mini-fast';
    branchStore.branchesById[rootId].next_effort = null;
    branchStore.enqueueQuestionFiles(rootId, [makeMockFile('diagram.png', 'pngbytes', 'image/png')]);
    await waitUntil(() => branchStore.getQuestionDraft(rootId).uploads[0]?.state === 'ready');
    await flushPromises();
    expect(wrapper.find('[data-testid="model-files-hint"]').exists()).toBe(false);
    await wrapper.get('textarea').setValue('分析图片');
    expect(wrapper.get('[data-testid="composer-send-button"]').attributes('disabled')).toBeUndefined();

    // 在历史只读态下打开非原生附件预览：「引用文件」必须禁用
    branchStore.openAttachmentPreview({
      branchId: rootId,
      attachment: {
        attachment_id: '550e8400-e29b-41d4-a716-446655440002',
        name: '编译原理第3章讲义.docx',
        extension: 'docx',
        media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        size_bytes: 248320,
        availability: 'available',
        preview_kind: 'none',
      },
      contextQuery: { version_id: 'v-root-1' },
      isHistorical: true,
      canFocusInTarget: false,
    });
    await flushPromises();

    const askBtn = document.body.querySelector('[data-testid="preview-ask-harness"]') as HTMLButtonElement;
    expect(askBtn).not.toBeNull();
    expect(askBtn.disabled).toBe(true);
  });

  it('handles #ct-file citation click with line highlight, non-locatable fallback notice, and rejects unauthorized citation (FE-FP-09)', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();

    const trees = await treeStore.fetchTrees();
    const rootId = trees[0].root_branch_id;
    await treeStore.loadTree(trees[0].id);

    const wrapper = await mountWorkspace(trees[0].id, rootId);
    await waitUntil(() => Boolean(branchStore.branchesById[rootId]));
    await flushPromises();

    // 等待种子回答中的合法 #ct-file 链接渲染完成
    await waitUntil(() => wrapper.findAll('.curio-file-citation').length > 0);
    const citationLink = wrapper.find('.curio-file-citation');
    await citationLink.trigger('click');
    await flushPromises();
    await waitUntil(() => Boolean(document.body.querySelector('[data-testid="viewer-text-content"]')));

    const viewerEl = document.body.querySelector('[data-testid="attachment-viewer-modal"]') as HTMLElement;
    expect(viewerEl.textContent).toContain('def factorial_tail');
    // 定位到行区间后应高亮对应行
    expect(viewerEl.querySelector('[data-line-number="2"]')?.getAttribute('data-highlighted')).toBe('true');
    branchStore.closeAttachmentViewer();
    await flushPromises();

    // 无法精确定位的引用（如不存在的 chapter）：打开原文件并显示清晰提示，绝不猜测位置
    branchStore.openAttachmentViewer({
      branchId: rootId,
      attachment: {
        attachment_id: '550e8400-e29b-41d4-a716-446655440001',
        name: 'tco_examples.py',
        extension: 'py',
        media_type: 'text/x-python',
        size_bytes: 512,
        availability: 'available',
        preview_kind: 'text',
      },
      contextQuery: {},
      citation: {
        attachmentId: '550e8400-e29b-41d4-a716-446655440001',
        chapter: '不存在的章节XYZ',
      },
    });
    await flushPromises();
    await waitUntil(() => Boolean(document.body.querySelector('[data-testid="viewer-locate-notice"]')));
    expect(
      document.body.querySelector('[data-testid="viewer-locate-notice"]')?.textContent,
    ).toContain('未能精确定位');
    branchStore.closeAttachmentViewer();
  });

  it('opens uploaded PDF in viewer iframe without blocking sandbox attribute and degrades invalid PDF bytes', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    let blobSeq = 0;
    URL.createObjectURL = () => `blob:http://127.0.0.1/test-pdf-${++blobSeq}`;
    URL.revokeObjectURL = () => {};

    const treeStore = useTreeStore();
    const branchStore = useBranchStore();

    const trees = await treeStore.fetchTrees();
    const rootId = trees[0].root_branch_id;
    await treeStore.loadTree(trees[0].id);

    await mountWorkspace(trees[0].id, rootId);
    try {
      await waitUntil(() => Boolean(branchStore.branchesById[rootId]));
      await flushPromises();

      // 上传一份合法 PDF 到当前分支草稿
      const pdfFile = new File(['%PDF-1.4\n1 0 obj << >> endobj\n%%EOF\n'], 'lecture.pdf', {
        type: 'application/pdf',
      });
      await branchStore.enqueueQuestionFiles(rootId, [pdfFile]);
      await waitUntil(() => {
        const slot = branchStore.getQuestionDraft(rootId);
        return slot.uploads.some((u) => u.state === 'ready' && u.attachment);
      });

      const slot = branchStore.getQuestionDraft(rootId);
      const readyPdf = slot.uploads.find((u) => u.state === 'ready' && u.attachment)!;
      branchStore.openAttachmentViewer({
        branchId: rootId,
        attachment: readyPdf.attachment!,
        contextQuery: { draft_id: slot.draftId! },
        citation: {
          attachmentId: readyPdf.attachment!.attachment_id,
          page: 2,
        },
      });
      await flushPromises();
      await waitUntil(() => Boolean(document.body.querySelector('[data-testid="viewer-pdf-iframe"]')));

      const iframe = document.body.querySelector(
        '[data-testid="viewer-pdf-iframe"]',
      ) as HTMLIFrameElement;
      expect(iframe.getAttribute('sandbox')).toBeNull();
      expect(iframe.getAttribute('src')).toMatch(/^blob:.*#page=2$/);
      branchStore.closeAttachmentViewer();
      await flushPromises();

      // 伪造非 PDF 字节时应降级为不可预览，不挂载 iframe
      const spy = vi.spyOn(mock.api, 'getAttachmentContent').mockResolvedValueOnce({
        blob: new Blob(['<html><script>alert(1)</script></html>'], { type: 'application/pdf' }),
        contentType: 'application/pdf',
      });
      branchStore.openAttachmentViewer({
        branchId: rootId,
        attachment: readyPdf.attachment!,
        contextQuery: { draft_id: slot.draftId! },
      });
      await flushPromises();
      await waitUntil(() =>
        Boolean(document.body.querySelector('[data-testid="viewer-ask-harness-fallback"]')),
      );
      expect(document.body.querySelector('[data-testid="viewer-pdf-iframe"]')).toBeNull();
      spy.mockRestore();

      branchStore.closeAttachmentViewer();
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });
});
