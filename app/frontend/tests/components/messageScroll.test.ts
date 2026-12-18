import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { nextTick } from 'vue';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import BranchPane from '@/components/workspace/BranchPane.vue';
import Composer from '@/components/workspace/Composer.vue';
import { useBranchStore, useRunStore } from '@/stores';
import type { AnchorRecord, BranchDetail, RunSnapshot } from '@/types/api';

const anchor: AnchorRecord = {
  id: 'a',
  message_version_id: 'v',
  child_branch_id: 'child',
  child_branch_title: '子分支',
  created_at: '',
  exact_text: '递归',
  start_offset: 0,
  end_offset: 2,
  prefix: '',
  suffix: '',
  normalization_version: 1,
};
const branch: BranchDetail = {
  id: 'parent',
  tree_id: 'tree',
  title: '父分支',
  parent_branch_id: null,
  revision: 1,
  session_generation: 1,
  source: null,
  active_run: null,
  current_tip_version_id: 'v',
  turns: [
    {
      question_message_id: 'q',
      question_version_id: 'qv',
      question_text: '问题',
      question_created_at: '',
      can_regenerate: false,
      regenerate_disabled_reason: null,
      active_answer_version_id: 'v',
      answer_versions: [
        {
          id: 'v',
          message_id: 'answer',
          branch_id: 'parent',
          role: 'assistant',
          version_index: 1,
          raw_text: '递归',
          normalized_text: '递归',
          normalization_version: 1,
          model: null,
          effort: null,
          search_enabled: false,
          status: 'completed',
          error: null,
          run_id: null,
          created_at: '',
          anchors: [anchor],
        },
      ],
    },
  ],
};
const run: RunSnapshot = {
  run_id: 'r-scroll-1',
  branch_id: branch.id,
  message_id: 'next',
  pending_approval: null,
  updated_at: '',
  answer_version_id: 'av-next',
  visible_status: 'running',
  seq: 1,
  text: '长回答段落一',
  error: null,
  model: 'gpt-6-luna',
  effort: 'low',
  status: 'running',
  completed_version_id: null,
};

const button = '[data-testid="scroll-to-bottom-button"]';
const resize = new WeakMap<Element, () => void>();
const jump = vi.fn();
const previous = HTMLElement.prototype.scrollIntoView;
enableAutoUnmount(afterEach);

beforeEach(() => {
  setActivePinia(createPinia());
  HTMLElement.prototype.scrollIntoView = jump;
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(private callback: () => void) {}
      observe(el: Element) {
        resize.set(el, this.callback);
      }
      disconnect() {}
    },
  );
});

afterEach(() => {
  HTMLElement.prototype.scrollIntoView = previous;
  vi.unstubAllGlobals();
});

async function openPane(id = branch.id, role: 'single' | 'parent' | 'current' = 'single') {
  const store = useBranchStore();
  store.branchesById[id] = { ...structuredClone(branch), id };
  const pane = mount(BranchPane, {
    attachTo: document.body,
    props: { branchId: id, role },
  });
  const viewport = pane.get<HTMLElement>('.overflow-y-auto');
  const el = viewport.element;
  let height = 1500;
  Object.defineProperty(el, 'scrollHeight', { get: () => height, configurable: true });
  Object.defineProperty(el, 'clientHeight', { value: 400 });
  await flushPromises();
  const expanded = () =>
    pane.get('[data-testid="composer-section"]').attributes('data-expanded') === 'true';
  const layout = async (newHeight: number) => {
    height = newHeight;
    resize.get(el.firstElementChild!)!();
    await nextTick();
  };
  const scroll = async (top: number) => {
    el.scrollTop = top;
    await viewport.trigger('scroll');
  };
  const send = async () => {
    const composer = pane.getComponent(Composer);
    composer.vm.$emit('submitting', id, true);
    await addTurn();
    composer.vm.$emit('submitting', id, false);
    await nextTick();
  };
  await layout(height);
  return { pane, el, layout, scroll, send, expanded };
}

async function addTurn() {
  const detail = useBranchStore().branchesById[branch.id];
  detail.turns.push({
    ...branch.turns[0],
    question_message_id: run.message_id,
    active_answer_version_id: run.answer_version_id,
    answer_versions: [
      {
        ...branch.turns[0].answer_versions[0],
        id: run.answer_version_id,
        run_id: run.run_id,
        status: 'running',
        raw_text: '',
        anchors: [],
      },
    ],
  });
  detail.active_run = run;
  useRunStore().applyRunSnapshot(run);
  await flushPromises();
}

async function complete() {
  useRunStore().applyRunSnapshot({
    ...run,
    text: '长回答段落一\n\n长回答末尾',
    seq: 2,
    status: 'completed',
    visible_status: 'completed',
    completed_version_id: run.answer_version_id,
  });
  await flushPromises();
}

async function showHistoricalView() {
  const store = useBranchStore();
  store.historicalViewByBranch[branch.id] = {
    branch_id: branch.id,
    tree_id: branch.tree_id,
    is_historical: true,
    version: store.branchesById[branch.id].turns[0].answer_versions[0],
    question_message_id: 'q',
    question_text: '首问',
    question_created_at: '',
    subsequent_turns: [],
  };
  await nextTick();
}

it('只在首问前显示一次最初的引文，历史视图从后续问题开始时不显示', async () => {
  const { pane } = await openPane();
  const store = useBranchStore();
  const detail = store.branchesById[branch.id];
  const quote = '[data-testid="source-quote-content"]';
  expect(pane.find(quote).exists()).toBe(false);
  detail.source = { parent_branch_id: 'root', parent_branch_title: '根', anchor };
  await addTurn();
  expect(pane.findAll(quote)).toHaveLength(1);
  const block = pane.get(quote);
  expect(block.text()).toBe('递归');
  expect(block.element.nextElementSibling).toBe(pane.get('article').element);
  expect(pane.findAll('[data-testid="question-bubble"]')).toHaveLength(2);
  await showHistoricalView();
  expect(pane.get(quote).text()).toBe('递归');
  store.historicalViewByBranch[branch.id]!.question_message_id = 'later';
  await nextTick();
  expect(pane.find(quote).exists()).toBe(false);
});

it('consumes a parent jump once and preserves the reading position when sending off the bottom', async () => {
  const store = useBranchStore();
  store.jumpHighlightTarget = { branchId: branch.id, versionId: 'v', anchor, timestamp: 1 };
  const { pane, el, layout, scroll, send } = await openPane();
  expect(store.jumpHighlightTarget).toBeNull();
  expect(pane.find('.curio-anchor-flash').exists()).toBe(true);
  expect(el.firstElementChild?.className).toContain('pb-52');
  await layout(1500);
  expect(el.scrollTop).toBe(0);
  await scroll(1090);
  expect(pane.get(button).attributes('aria-label')).toBe('回到底部');
  expect(pane.get(button).find('.curio-status-pulse').exists()).toBe(false);
  await send();
  await layout(2100);
  expect(el.scrollTop).toBe(1090);
  expect(pane.get(button).findAll('.curio-status-pulse')).toHaveLength(3);
  await complete();
  await layout(2400);
  expect(el.scrollTop).toBe(1090);
  expect(pane.get(button).find('.curio-status-pulse').exists()).toBe(false);
  expect(pane.get(button).get('svg').classes()).not.toContain('hidden');
  await pane.get(button).trigger('click');
  expect(el.scrollTop).toBe(2000);
  expect(pane.find(button).exists()).toBe(false);
  expect(jump).toHaveBeenCalledOnce();
});

it.each(['', '未发送的草稿'])(
  'collapses and jumps to the bottom in one click with draft "%s"',
  async (draft) => {
    useBranchStore().getQuestionDraft(branch.id).question = draft;
    const { pane, el, scroll } = await openPane();
    await scroll(200);
    const composer = pane.get('[data-testid="composer-section"]');
    const input = pane.get<HTMLTextAreaElement>('textarea').element;
    await pane.get('[aria-label="展开输入框"]').trigger('click');
    expect(composer.attributes('data-expanded')).toBe('true');

    // 按下时不能先转移焦点，否则输入区收起会让按钮在松开前移出指针。
    const down = new MouseEvent('mousedown', { bubbles: true, cancelable: true, button: 0 });
    pane.get(button).element.dispatchEvent(down);
    expect(down.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(input);
    expect(el.scrollTop).toBe(200);
    await pane.get(button).trigger('click');
    expect(el.scrollTop).toBe(1100);
    expect(pane.find(button).exists()).toBe(false);
    expect(document.activeElement).not.toBe(input);
    expect(composer.attributes('data-expanded')).toBe('false');

    await scroll(200);
    expect(composer.attributes('data-expanded')).toBe('false');
    await pane.get('[aria-label="展开输入框"]').trigger('click');
    expect(document.activeElement).toBe(input);
    await nextTick();
    expect(composer.attributes('data-expanded')).toBe('true');
    expect(input.value).toBe(draft);
  },
);

it('follows actual height changes, pauses on manual scroll and resumes on click', async () => {
  const { pane, el, layout, scroll, send } = await openPane();
  expect(el.scrollTop).toBe(1100);
  await scroll(500);
  await scroll(1099.5);
  await send();
  await layout(1800);
  expect(el.scrollTop).toBe(1400);
  await scroll(1400); // 程序自身的 scroll 事件
  await layout(1900);
  expect(el.scrollTop).toBe(1500);
  expect(pane.find(button).exists()).toBe(false);

  await scroll(1470);
  await layout(2400);
  expect(el.scrollTop).toBe(1470);
  expect(useBranchStore().getScrollTop(branch.id)).toBe(1470);
  expect(pane.get(button).findAll('.curio-status-pulse')).toHaveLength(3);
  await pane.get(button).trigger('click');
  expect(el.scrollTop).toBe(2000);
  await layout(2800);
  expect(el.scrollTop).toBe(2400);
  await complete();
  useBranchStore().branchesById[branch.id].active_run = null;
  await nextTick();
  await layout(2900); // 生成结束后展开详情，不再跟随布局变化。
  expect(el.scrollTop).toBe(2400);
  expect(pane.find(button).exists()).toBe(true);
  expect(jump).not.toHaveBeenCalled();
});

it('respects scroll before the send response, including a pending scroll event', async () => {
  const { pane, el, layout, send } = await openPane();
  const pending = send();
  el.scrollTop = 690;
  await pending;
  await layout(2250);
  expect(el.scrollTop).toBe(690);
  expect(pane.find(button).exists()).toBe(true);
});

it('follows a final batch arriving before the next resize notification only while pinned', async () => {
  const { el, send } = await openPane();
  await send();
  Object.defineProperty(el, 'scrollHeight', { value: 2680 });
  useBranchStore().branchesById[branch.id].active_run = null;
  await complete();
  expect(el.scrollTop).toBe(2280);
});

it('accepts a click during submission and releases the position if submission fails', async () => {
  const { el, pane, layout, scroll } = await openPane();
  await scroll(500);
  const composer = pane.getComponent(Composer);
  composer.vm.$emit('submitting', branch.id, true);
  await pane.get(button).trigger('click');
  await layout(1750);
  expect(el.scrollTop).toBe(1350);
  composer.vm.$emit('submitting', branch.id, false);
  await nextTick();
  await layout(1900);
  expect(el.scrollTop).toBe(1350);
});

it('keeps the streamed text while waiting for the final branch snapshot', async () => {
  const { pane, el, layout, send, scroll } = await openPane();
  await send();
  await layout(2800);
  await scroll(2050);
  expect(pane.text()).toContain(run.text);
  await complete();
  expect(pane.text()).toContain('长回答末尾');
  const detail = useBranchStore().branchesById[branch.id];
  detail.active_run = null;
  const version = detail.turns[1].answer_versions[0];
  version.status = 'completed';
  version.raw_text = '最终版本';
  await flushPromises();
  expect(pane.text()).toContain('最终版本');
  await layout(2950);
  expect(el.scrollTop).toBe(2050);
  expect(jump).not.toHaveBeenCalled();
});

it('keeps saved positions and the two panes independent', async () => {
  useBranchStore().setScrollTop('child', 450);
  const parent = await openPane(branch.id, 'parent');
  const child = await openPane('child', 'current');
  await parent.send();
  await parent.layout(2100);
  await child.layout(1900);
  expect(parent.el.scrollTop).toBe(1700);
  expect(child.el.scrollTop).toBe(450);
  expect(child.pane.get(button).find('.curio-status-pulse').exists()).toBe(false);
  await parent.scroll(800);
  await child.pane.get(button).trigger('click');
  await parent.layout(2300);
  expect(parent.el.scrollTop).toBe(800);
  expect(child.el.scrollTop).toBe(1500);
});

it('keeps an existing conversation collapsed regardless of scroll position and space', async () => {
  const { expanded, scroll, layout, pane, el } = await openPane();
  expect(expanded()).toBe(false);
  await scroll(1080);
  expect(pane.find(button).exists()).toBe(true);
  expect(expanded()).toBe(false);
  await pane.get(button).trigger('click');
  expect(el.scrollTop).toBe(1100);
  expect(expanded()).toBe(false);
  await scroll(0);
  await layout(120);
  resize.get(el)!();
  await nextTick();
  expect(expanded()).toBe(false);
  expect(document.activeElement).not.toBe(pane.get('textarea').element);
});

it('restores drafts without carrying editing state across branches', async () => {
  const store = useBranchStore();
  store.branchesById.child = { ...structuredClone(branch), id: 'child', parent_branch_id: branch.id };
  store.getQuestionDraft(branch.id).question = '父分支草稿';
  store.getQuestionDraft('child').question = '子分支草稿';
  const { pane, expanded } = await openPane();
  await pane.get('[aria-label="展开输入框"]').trigger('click');
  expect(expanded()).toBe(true);
  await pane.setProps({ branchId: 'child' });
  expect(expanded()).toBe(false);
  expect(pane.get('[data-testid="composer-capsule"]').text()).toContain('子分支草稿');
  await pane.setProps({ branchId: branch.id });
  expect(expanded()).toBe(false);
  expect(pane.get('[data-testid="composer-capsule"]').text()).toContain('父分支草稿');
});

it('keeps a first question open on blur and collapses when the first turn appears', async () => {
  const { pane, expanded } = await openPane();
  const detail = useBranchStore().branchesById[branch.id];
  detail.turns = [];
  await nextTick();
  expect(expanded()).toBe(true);
  const input = pane.get<HTMLTextAreaElement>('textarea').element;
  input.focus();
  input.blur();
  await nextTick();
  expect(expanded()).toBe(true);
  input.focus();
  detail.turns = structuredClone(branch.turns);
  await nextTick();
  expect(expanded()).toBe(false);
});

it('keeps editing open until blur and leaves the generating pane collapsed', async () => {
  const parent = await openPane(branch.id, 'parent');
  const child = await openPane('child', 'current');
  const input = child.pane.get<HTMLTextAreaElement>('textarea').element;
  await child.pane.get('[aria-label="展开输入框"]').trigger('click');
  await child.scroll(0);
  expect(child.expanded()).toBe(true);
  await parent.send();
  await parent.layout(1900);
  expect(parent.expanded()).toBe(false);
  expect(parent.pane.get('[data-testid="composer-capsule"]').text()).toContain('取消');
  expect(child.expanded()).toBe(true);
  input.blur();
  await nextTick();
  expect(child.expanded()).toBe(false);
  await parent.scroll(1000);
  await parent.layout(2100);
  expect(parent.expanded()).toBe(false);
  await parent.pane.get(button).trigger('click');
  await parent.layout(2400);
  await complete();
  expect(parent.expanded()).toBe(false);
  expect(child.expanded()).toBe(false);
});
