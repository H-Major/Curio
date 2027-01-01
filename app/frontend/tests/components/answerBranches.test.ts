import { workspacePinia } from '../workspaceAccount';
import App from '@/Workspace.vue';
import * as transitions from '@/lib/layerTransition';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { getActivePinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createMemoryHistory, createRouter } from 'vue-router';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import BranchWorkspaceView from '@/components/views/BranchWorkspaceView.vue';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import { applyHighlightsToDom } from '@/engine/domHighlighter';
import type { AnchorRecord, MessageVersionDetail } from '@/types/api';

const scroll = vi.fn();
const previous = HTMLElement.prototype.scrollIntoView;
let mock: MockCurioServer;

enableAutoUnmount(afterEach);
beforeEach(async () => {
  localStorage.clear();
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  HTMLElement.prototype.scrollIntoView = scroll;
  await useSettingsStore().init();
  await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
});

afterEach(() => {
  useRunStore().disposeWs();
  setTransportForTest(null);
  HTMLElement.prototype.scrollIntoView = previous;
});

const menu = () =>
  document.querySelector<HTMLButtonElement>('[aria-label="回答操作"] [role="menuitem"]');
const childPane = () => document.querySelector<HTMLElement>('[data-testid="child-pane"]');

async function openAnswerMenu(target: Element, clientX = 260, clientY = 170) {
  // Use a native event so a system clock adjustment cannot predate Vue's listener.
  const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX, clientY });
  expect(target.dispatchEvent(event)).toBe(false);
  await flushPromises();
  expect(menu()?.textContent).toContain('新建分支');
}

it('branches from the clicked earlier answer, then jumps to its bubble without drawing a quote', async () => {
  const store = useBranchStore();
  const runs = useRunStore();
  runs.initWs();
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        name: 'branch',
        path: '/trees/:treeId/branches/:branchId',
        component: BranchWorkspaceView,
        props: true,
      },
    ],
  });
  const props = { treeId: 'tree-recursion', branchId: 'b-root' };
  await router.push({ name: 'branch', params: props });
  const wrapper = mount(App, { attachTo: document.body, global: { plugins: [router] } });
  await vi.waitFor(() =>
    expect(wrapper.findAll('[data-testid="answer-bubble"]').length).toBeGreaterThan(1),
  );
  const first = wrapper.get('article[data-version-id]');
  const sourceId = first.attributes('data-version-id');
  const bubble = first.get('[data-testid="answer-bubble"]');
  const anchor = { kind: 'answer' as const, message_version_id: sourceId };
  const snapshot = vi.spyOn(transitions, 'captureTransitionGhost');
  const initial = await mock.api.listBranchDrafts('b-root');
  first.get('[data-testid="question-bubble"]').element.dispatchEvent(
    new MouseEvent('contextmenu', { bubbles: true, cancelable: true }),
  );
  await flushPromises();
  expect(menu()).toBeNull();
  await openAnswerMenu(bubble.element);
  document.body.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
  await flushPromises();
  expect(menu()).toBeNull();
  const shortcut = new KeyboardEvent('keydown', {
    key: 'F10', shiftKey: true, bubbles: true, cancelable: true,
  });
  expect(bubble.element.dispatchEvent(shortcut)).toBe(false);
  await flushPromises();
  expect(document.activeElement).toBe(menu());
  menu()!.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'Escape' }));
  await flushPromises();
  expect(menu()).toBeNull();
  expect(document.activeElement).toBe(bubble.element);
  expect(await mock.api.listBranchDrafts('b-root')).toEqual(initial);
  await openAnswerMenu(bubble.element);
  menu()!.click();
  await flushPromises();
  expect(store.childSession!.anchor).toEqual(anchor);
  expect(snapshot).toHaveBeenCalledOnce();
  snapshot.mockClear();
  expect(document.querySelector('[data-testid="child-branch-popover"]')).toBeNull();
  expect(childPane()?.querySelector('[data-testid="source-quote-content"]')).toBeNull();
  const input = childPane()!.querySelector('textarea')!;
  input.focus();
  await flushPromises();
  expect(input.placeholder).toBe('');
  expect(childPane()?.querySelector('[data-testid="composer-toggle"]')?.getAttribute('aria-expanded')).toBe('false');
  expect(wrapper.get('[data-testid="child-draft-row"]').attributes('aria-current')).toBe('page');
  const request = vi.spyOn(mock.api, 'createChildBranch');
  store.updateChild({ question: '[超限] 测试保留草稿' });
  await flushPromises();
  childPane()!.querySelector<HTMLButtonElement>('[data-testid="composer-send-button"]')!.click();
  await vi.waitFor(() => expect(store.childSession!.status).toBe('failed'), { timeout: 3000 });
  expect(store.childSession!.question).toContain('测试保留草稿');
  expect(childPane()?.textContent).not.toContain('设置分支摘要');
  expect(childPane()?.textContent).not.toContain('选文');
  store.updateChild({ question: '追问第一轮' });
  await flushPromises();
  childPane()!.querySelector<HTMLButtonElement>('[data-testid="composer-send-button"]')!.click();
  await vi.waitFor(() => expect(router.currentRoute.value.params.branchId).not.toBe('b-root'), {
    timeout: 4000,
  });
  const child = String(router.currentRoute.value.params.branchId);
  expect(request.mock.calls.at(-1)?.[1].anchor).toEqual(anchor);
  expect(request.mock.calls.at(-1)?.[1]).not.toHaveProperty('title');
  await vi.waitFor(() => expect(store.currentBranch?.id).toBe(child));
  // 首问页已在子层，草稿落库、准备失败、重试和转为正式分支都不应再创建退场快照。
  expect(snapshot).not.toHaveBeenCalled();
  expect(store.currentBranch?.source?.anchor).toMatchObject(anchor);
  expect(store.currentBranch?.source?.anchor).not.toHaveProperty('exact_text');
  expect(store.currentBranch?.title).toBe('追问第一轮');
  expect((await mock.api.getBranchPreview(child)).source_quote).toBeNull();
  expect(wrapper.find('[data-testid="source-quote-content"]').exists()).toBe(false);
  expect(wrapper.find('[data-testid="jump-parent-button"]').exists()).toBe(true);
  scroll.mockClear();
  const toggle = wrapper.get<HTMLButtonElement>('[data-testid="view-mode-toggle"]');
  expect(toggle.element.disabled).toBe(false);
  toggle.element.click();
  await flushPromises();
  expect(toggle.attributes('data-view-mode')).toBe('dual');
  await vi.waitFor(() =>
    expect(scroll).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' }),
  );
  expect(store.degradedAnchorNotice).toBeNull();
  expect(wrapper.find('header [aria-label="定位来源回答"]').exists()).toBe(false);
  expect(wrapper.find('[data-testid="locate-source-in-parent"]').exists()).toBe(false);
  const parent = wrapper.get('[data-testid="branch-pane-parent"]');
  await openAnswerMenu(parent.get('[data-testid="answer-bubble"]').element, 0, 0);
  menu()!.click();
  await flushPromises();
  expect(store.childSession!.parentBranchId).toBe('b-root');
  expect(snapshot).not.toHaveBeenCalled(); // 左栏新建兄弟分支，右栏层级未变。
  expect(store.childSession!.anchor).toEqual(anchor);
  expect(childPane()?.querySelector('[data-testid="jump-parent-button"]')).toBeNull();
  const back = wrapper.get<HTMLButtonElement>('header [data-testid="jump-parent-button"]');
  expect(back.element.disabled).toBe(false);
  back.element.click();
  await vi.waitFor(() => expect(childPane()).toBeNull());
  expect(router.currentRoute.value.params.branchId).toBe('b-root');
  expect(snapshot).toHaveBeenCalledOnce();
  snapshot.mockRestore();
  await vi.waitFor(() => expect(runs.getActiveRunForBranch(child)).toBeNull(), { timeout: 3000 });
}, 10000);

it('keeps native actions on links, selected text, history and non-completed messages, and dismisses stale menus', async () => {
  const version = (await mock.api.getBranch('b-root')).turns[0].answer_versions[0];
  const wrapper = mount(MessageBubble, {
    attachTo: document.body,
    props: {
      branchId: 'b-root',
      questionMessageId: 'q',
      questionText: 'Q',
      questionCreatedAt: '',
      version,
    },
  });
  const bubble = wrapper.get('[data-testid="answer-bubble"]');
  const action = '[data-testid="answer-actions"] button[aria-label="新建分支"]';
  await wrapper.get(action).trigger('click');
  expect(wrapper.emitted('branch-source')).toEqual([
    [expect.objectContaining({ anchor: { kind: 'answer', message_version_id: version.id } })],
  ]);
  const link = document.createElement('a');
  bubble.element.append(link);
  const event = () =>
    new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 20, clientY: 30 });
  expect(link.dispatchEvent(event())).toBe(true);
  const selection = vi.spyOn(window, 'getSelection').mockReturnValue({
    isCollapsed: false,
    rangeCount: 1,
    getRangeAt: () => ({ getClientRects: () => [{ left: 10, top: 20, right: 50, bottom: 40 }] }),
  } as unknown as Selection);
  expect(bubble.element.dispatchEvent(event())).toBe(true);
  selection.mockRestore();
  expect(bubble.element.dispatchEvent(event())).toBe(false);
  await flushPromises();
  expect(menu()).toBeTruthy();
  await wrapper.setProps({ version: { ...version, id: 'changed' } });
  expect(menu()).toBeNull();
  await wrapper.setProps({ isHistoricalMode: true });
  expect(wrapper.find(action).exists()).toBe(false);
  expect(bubble.element.dispatchEvent(event())).toBe(true);
  for (const status of [
    'cancelled',
    'queued',
    'running',
    'failed',
    'interrupted',
  ] as MessageVersionDetail['status'][]) {
    await wrapper.setProps({ isHistoricalMode: false, version: { ...version, status } });
    expect(bubble.element.dispatchEvent(event())).toBe(true);
    expect(wrapper.find(action).exists()).toBe(false);
  }
  expect(wrapper.emitted('branch-source')).toHaveLength(1);
});

async function mountAnswerWorkspace() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{
      name: 'branch',
      path: '/trees/:treeId/branches/:branchId',
      component: BranchWorkspaceView,
      props: true,
    }],
  });
  await router.push({ name: 'branch', params: { treeId: 'tree-recursion', branchId: 'b-root' } });
  const wrapper = mount(App, {
    attachTo: document.body,
    global: { plugins: [getActivePinia()!, router] },
  });
  const prose = '[data-testid="answer-bubble"] .curio-prose';
  const second = '[data-version-id="v-root-a2-v2"] ' + prose;
  await vi.waitFor(() => expect(wrapper.get(second).find('p').exists()).toBe(true));
  return { wrapper, prose, second };
}

it('adds optional notes to selections without sending, preserves draft text and submits full quotes', async () => {
  const { wrapper, prose } = await mountAnswerWorkspace();
  const store = useBranchStore();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const body = wrapper.get<HTMLTextAreaElement>('textarea[aria-label="输入问题"]');
  const quote = '很长的一段原文，用于验证输入框只截断展示，不截断发送的内容。\n\n补充：仍然是原文';
  const open = async (text: string) => {
    window.getSelection()!.selectAllChildren(wrapper.get(prose).get('p').element);
    store.setActiveSelection({
      branchId: 'b-root',
      anchor: {
        message_version_id: 'v-root-a1', start_offset: 0, end_offset: text.length,
        exact_text: text, prefix: '', suffix: '', normalization_version: 1,
      },
      rect: { top: 100, left: 0, width: 60, height: 16 },
    });
    await flushPromises();
    const panel = document.querySelector<HTMLElement>('[data-testid="selection-popover"]')!;
    const add = Array.from(panel.querySelectorAll('button')).find(b => b.textContent?.includes('添加到对话'));
    add!.click();
    await flushPromises();
    const input = panel.querySelector('input')!;
    expect(panel.textContent).not.toContain(text);
    expect(document.activeElement).toBe(input);
    document.dispatchEvent(new Event('selectionchange'));
    await flushPromises();
    expect(input.isConnected).toBe(true);
    return { panel, input };
  };

  await body.setValue('草稿');
  const cancelled = await open('取消的引用');
  cancelled.panel.querySelector<HTMLButtonElement>('[aria-label="取消"]')!.click();
  await flushPromises();
  expect(store.getDraft('b-root')).toBe('草稿');
  for (const note of ['', '点外部也保留']) {
    const outside = await open('点击别处');
    outside.input.value = note;
    document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    await flushPromises();
    expect(outside.input.isConnected).toBe(false);
    expect(store.getDraft('b-root')).toContain('点击别处');
    if (note) expect(store.getDraft('b-root')).toContain(note);
    expect(document.activeElement).not.toBe(body.element);
    await wrapper.get('[data-testid="draft-quote"] button').trigger('click');
  }
  const blank = await open('第一段');
  blank.panel.querySelector<HTMLButtonElement>('[aria-label="完成"]')!.click();
  await flushPromises();
  expect(body.element.value).toBe('草稿');
  const { input } = await open(quote);
  input.value = '请展开';
  input.dispatchEvent(new Event('input', { bubbles: true }));
  const enter = (isComposing: boolean) =>
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, isComposing }));
  enter(true);
  await flushPromises();
  expect(input.isConnected).toBe(true);
  enter(false);
  await flushPromises();
  const chips = wrapper.findAll('[data-testid="draft-quote"]');
  expect(chips).toHaveLength(2);
  expect(chips[1].text()).toBe(quote);
  expect(document.activeElement).toBe(body.element);
  await chips[0].get('button').trigger('click');
  await body.setValue('');
  expect(submit).not.toHaveBeenCalled();
  await wrapper.get('[data-testid="composer-send-button"]').trigger('click');
  await vi.waitFor(() => expect(submit).toHaveBeenCalledOnce());
  const sent = submit.mock.calls[0][1].question;
  expect(sent).toContain(quote.replaceAll('\n', '\n> '));
  expect(sent).toContain('请展开');
  expect(sent).not.toContain('第一段');
  await vi.waitFor(() => expect(wrapper.find('[data-testid="draft-quote"]').exists()).toBe(false));
});

it('shows a selection branch action only for a valid range and silently dismisses an invalid selection', async () => {
  const { wrapper, prose, second } = await mountAnswerWorkspace();
  const first = '[data-version-id="v-root-a1"] ' + prose;
  const firstText = () => wrapper.get(first).get('p').element.firstChild!;
  const secondText = () => wrapper.get(second).get('p').element.firstChild!;
  const selection = window.getSelection()!;
  const branchAction = () => document.querySelector<HTMLButtonElement>('[data-testid="selection-popover"] button');
  const notifications = () => document.querySelectorAll('.curio-toasts [aria-label="关闭通知"]').length;
  const initialNotifications = notifications();

  function selectTo(endNode: Node) {
    const range = document.createRange();
    range.setStart(firstText(), 0);
    range.setEnd(endNode, 3);
    // jsdom does not implement range geometry.
    Object.assign(range, { getBoundingClientRect: () => new DOMRect(120, 200, 40, 20) });
    selection.removeAllRanges();
    selection.addRange(range);
  }

  async function release(target: Element) {
    target.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, button: 0 }));
    await flushPromises();
  }

  selectTo(secondText());
  await release(wrapper.get(second).element);
  expect(branchAction()).toBeNull();
  expect(notifications()).toBe(initialNotifications);
  expect(selection.toString()).toContain(firstText().textContent!);

  selectTo(firstText());
  await release(wrapper.get(first).element);
  expect(branchAction()?.textContent).toContain('新建分支');

  const changed = new Promise<void>((resolve) => {
    document.addEventListener('selectionchange', () => resolve(), { once: true });
  });
  selection.extend(secondText(), 3);
  await changed;
  await flushPromises();
  expect(branchAction()).toBeNull();
  expect(notifications()).toBe(initialNotifications);

  selectTo(firstText());
  const quote = selection.toString();
  await release(wrapper.get(first).element);
  expect(branchAction()?.textContent).toContain('新建分支');
  branchAction()!.click();
  await vi.waitFor(() =>
    expect(childPane()?.querySelector('[data-testid="source-quote-content"]')?.textContent)
      .toBe(quote),
  );
});

it('never treats an answer anchor as a text highlight, overlap badge or failed selection', () => {
  const root = document.createElement('div');
  root.textContent = '递归问题';
  const common = { message_version_id: 'v', child_branch_title: 'B', created_at: '' };
  const answer: AnchorRecord = { ...common, kind: 'answer', id: 'a', child_branch_id: 'b' };
  const selected: AnchorRecord = {
    ...common,
    kind: 'selection',
    id: 's',
    child_branch_id: 'c',
    start_offset: 0,
    end_offset: 2,
    exact_text: '递归',
    prefix: '',
    suffix: '问题',
    normalization_version: 1,
  };
  const report = applyHighlightsToDom(root, [answer, selected], { flashAnchorId: answer.id });
  expect(report.failedAnchors).toEqual([]);
  expect(report.locatedAnchorIds).toEqual(['s']);
  expect(report.flashElement).toBeNull();
  expect(root.querySelector('mark')?.textContent).toBe('递归');
  expect(root.querySelector('.curio-anchor-badge')).toBeNull();
});

it('SC-02 quotes the displayed side chat and creates a new one after collapse', async () => {
  const { wrapper, prose } = await mountAnswerWorkspace();
  const branch = useBranchStore();
  const question = wrapper.get<HTMLTextAreaElement>('textarea[aria-label="输入问题"]');
  await question.setValue('主聊草稿');
  const add = async (text:string,sideOnly=false) => {
    window.getSelection()!.selectAllChildren(wrapper.get(prose).get('p').element);
    branch.setActiveSelection({
      branchId:'b-root', sideOnly,
      anchor:{message_version_id:'v-root-a1',start_offset:0,end_offset:text.length,
        exact_text:text,prefix:'',suffix:'',normalization_version:1},
      rect:{top:100,left:0,width:60,height:16},
    });
    await flushPromises();
    const panel=document.querySelector<HTMLElement>('[data-testid="selection-popover"]')!;
    if(sideOnly) expect(panel.textContent).not.toContain('新建分支');
    Array.from(panel.querySelectorAll('button')).find(b=>b.textContent?.includes('添加到侧聊'))!.click();
    await vi.waitFor(()=>expect(wrapper.get('section[aria-label="侧边聊天"]').text()).toContain(text));
  };
  await add('第一次引用');
  const input='textarea[aria-label="侧聊输入框"]';
  await wrapper.get(input).setValue('别丢这段输入');
  await add('来自生成中', true);
  expect(wrapper.get<HTMLTextAreaElement>(input).element.value).toBe('别丢这段输入');
  await wrapper.get('[aria-label="发送侧聊问题"]').trigger('click');
  await vi.waitFor(()=>expect(wrapper.text()).toContain('这是一条独立的侧聊回答'));
  await wrapper.get('header [aria-label="收起右侧栏"]').trigger('click');
  await add('另一页');
  expect(wrapper.findAll('[role="tab"]')).toHaveLength(2);
  await wrapper.get('[aria-label="关闭并删除此侧聊"]').trigger('click');
  await vi.waitFor(()=>expect(wrapper.text()).toContain('别丢这段输入'));
  expect(question.element.value).toBe('主聊草稿');
});

it('SC-10 routes /btw only on submit and keeps the main chat available',async()=>{
  const {wrapper}=await mountAnswerWorkspace();
  const normal=vi.spyOn(mock.api,'submitQuestion');
  const input=wrapper.get<HTMLTextAreaElement>('textarea[aria-label="输入问题"]');
  await input.setValue('/btw 解释一下');
  await input.trigger('keydown',{key:'Enter'});
  await vi.waitFor(()=>expect(wrapper.get('section[aria-label="侧边聊天"]').text()).toContain('解释一下'));
  expect(input.element.value).toBe('');
  expect(normal).not.toHaveBeenCalled();
  expect(useBranchStore().currentBranchId).toBe('b-root');
});
