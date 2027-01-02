import { workspacePinia } from '../workspaceAccount';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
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
  setActivePinia(workspacePinia());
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

async function openPane(
  id = branch.id,
  role: 'single' | 'parent' | 'current' = 'single',
  initialHeight = 1500,
) {
  const store = useBranchStore();
  store.branchesById[id] = { ...structuredClone(branch), id };
  const pane = mount(BranchPane, {
    attachTo: document.body,
    props: { branchId: id, role },
  });
  const viewport = pane.get<HTMLElement>('.overflow-y-auto');
  const el = viewport.element;
  const content = viewport.get<HTMLElement>('[data-message-content]').element;
  let height = initialHeight;
  Object.defineProperty(el, 'scrollHeight', { get: () => height, configurable: true });
  Object.defineProperty(el, 'clientHeight', { value: 400, configurable: true });
  await flushPromises();
  const expanded = () =>
    pane.get('[data-testid="composer-toggle"]').attributes('aria-expanded') === 'true';
  let inputHeight = 56;
  const composerArea = pane.get('[data-testid="composer-section"]').element.parentElement!;
  composerArea.getBoundingClientRect = () => {
    return new DOMRect(0, el.clientHeight - inputHeight, 600, inputHeight);
  };
  const resizeComposer = async (height: number) => {
    inputHeight = height;
    resize.get(composerArea)!();
    await nextTick();
  };
  const layout = async (newHeight: number) => {
    height = newHeight;
    // jsdom 不排版。末轮包含卡片下方的操作图标，卡片与该轮的下沿相差 32 px。
    const lastTurn = content.lastElementChild!;
    const padding = role === 'single' ? 228 : 208;
    const answer = lastTurn.querySelector('[data-answer-card]')!;
    answer.getBoundingClientRect = () =>
      new DOMRect(0, height - padding - el.scrollTop - 120, 600, 120);
    lastTurn.getBoundingClientRect = () =>
      new DOMRect(0, height - padding - el.scrollTop - 120, 600, 152);
    resize.get(content)!();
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
  return { pane, el, content, layout, scroll, send, expanded, resizeComposer };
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

it('历史只读视图没有输入框，离底时仍可回底', async () => {
  const { pane, scroll } = await openPane();
  await showHistoricalView();
  expect(pane.find('[data-testid="composer-section"]').exists()).toBe(false);
  await scroll(1070);
  expect(pane.find(button).exists()).toBe(true);
  await scroll(1100);
  expect(pane.find(button).exists()).toBe(false);
});

it('末轮刚好露出时隐藏回底按钮，输入框高度变化后按实际遮挡更新', async () => {
  const { pane, el, scroll, resizeComposer } = await openPane();
  await scroll(927.5);
  expect(pane.find(button).exists()).toBe(true);
  await scroll(928); // 末轮下沿与单行输入框上沿均为 344。
  expect(pane.find(button).exists()).toBe(false);
  await scroll(1000);
  expect(pane.find(button).exists()).toBe(false);
  await resizeComposer(200);
  expect(pane.find(button).exists()).toBe(true);
  await scroll(1072); // 增高后上沿移至 200。
  expect(pane.find(button).exists()).toBe(false);
  await scroll(1000);
  expect(pane.find(button).exists()).toBe(true);
  await resizeComposer(56);
  expect(pane.find(button).exists()).toBe(false);
  expect(el.scrollTop).toBe(1000);
});

it('按实际输入区高度留白，贴底时随高度移动，离底时保持原位', async () => {
  const { pane, el, content, resizeComposer, scroll } = await openPane();
  const toggle = pane.get('[data-testid="composer-toggle"]');
  Object.defineProperty(el, 'scrollHeight', {
    get: () => 1444 + parseFloat(content.style.paddingBottom),
  });
  expect(content.style.paddingBottom).toBe('56px');
  await toggle.trigger('click');
  expect(content.style.paddingBottom).toBe('56px');
  await resizeComposer(200);
  expect(content.style.paddingBottom).toBe('200px');
  expect(el.scrollTop).toBe(1244);
  await scroll(550);
  await resizeComposer(56);
  expect(content.style.paddingBottom).toBe('56px');
  expect(el.scrollTop).toBe(550);
});

it('键盘逐帧压缩视口时接住手动滑回的底部，离底阅读后不拉回', async () => {
  const { pane, el, scroll } = await openPane();
  await scroll(800);
  await scroll(1100);
  const shrink = async (height: number, scrollFirst = false) => {
    Object.defineProperty(el, 'clientHeight', { value: height, configurable: true });
    if (scrollFirst) {
      await pane.get('[data-message-scroll]').trigger('scroll');
      expect(pane.find(button).exists()).toBe(false);
    }
    resize.get(el)!();
    await nextTick();
  };
  await shrink(330);
  expect(el.scrollTop).toBe(1170);
  await shrink(140, true);
  expect(el.scrollTop).toBe(1360);
  expect(pane.find(button).exists()).toBe(false);
  // 用户已上滑，但原生 scroll 事件还未送达。
  el.scrollTop = 900;
  await shrink(120);
  expect(el.scrollTop).toBe(900);
  expect(pane.find(button).exists()).toBe(true);
});

it('短对话先用完底部空白，键盘继续上移时只滚动溢出的距离', async () => {
  const { el, pane } = await openPane(branch.id, 'single', 280);
  await pane.get('[data-message-scroll]').trigger('wheel', { deltaY: 1 });
  for (const height of [350, 280, 250]) {
    Object.defineProperty(el, 'clientHeight', { value: height, configurable: true });
    resize.get(el)!();
    expect(el.scrollTop).toBe(Math.max(0, 280 - height));
  }
});

it('生成中手动离底后，回答末尾被遮住才显示三点，恢复可见时不自动跟随', async () => {
  const { pane, el, scroll, send, layout } = await openPane();
  await send();
  await layout(1800);
  await scroll(1300);
  expect(pane.find(button).exists()).toBe(false);
  await layout(1872);
  expect(pane.find(button).exists()).toBe(false);
  await layout(1873);
  expect(pane.get(button).findAll('.curio-status-pulse')).toHaveLength(3);
  await scroll(1301);
  expect(pane.find(button).exists()).toBe(false);
  await layout(2000);
  expect(el.scrollTop).toBe(1301);
  expect(pane.find(button).exists()).toBe(true);
});

it('consumes a parent jump once and follows a new question even when sent off the bottom', async () => {
  const store = useBranchStore();
  store.jumpHighlightTarget = { branchId: branch.id, versionId: 'v', anchor, timestamp: 1 };
  const { pane, el, content, layout, scroll, send } = await openPane();
  expect(store.jumpHighlightTarget).toBeNull();
  expect(pane.find('.curio-anchor-flash').exists()).toBe(true);
  expect(content.style.paddingBottom).toBe('56px');
  await layout(1500);
  expect(el.scrollTop).toBe(0);
  await scroll(900);
  expect(pane.get(button).attributes('aria-label')).toBe('回到底部');
  expect(pane.get(button).find('.curio-status-pulse').exists()).toBe(false);
  await send();
  expect(el.scrollTop).toBe(1100);
  await layout(2100);
  expect(el.scrollTop).toBe(1700);
  await scroll(900);
  expect(pane.get(button).findAll('.curio-status-pulse')).toHaveLength(3);
  await complete();
  await layout(2400);
  expect(el.scrollTop).toBe(900);
  expect(pane.get(button).find('.curio-status-pulse').exists()).toBe(false);
  expect(pane.get(button).get('svg').classes()).not.toContain('hidden');
  await pane.get(button).trigger('click');
  expect(el.scrollTop).toBe(2000);
  expect(pane.find(button).exists()).toBe(false);
  expect(jump).toHaveBeenCalledOnce();
});

it.each(['', '未发送的草稿'])(
  'closes the popover and jumps to the bottom in one click with draft "%s"',
  async (draft) => {
    useBranchStore().getQuestionDraft(branch.id).question = draft;
    const { pane, el, scroll } = await openPane();
    await scroll(200);
    const toggle = pane.get('[data-testid="composer-toggle"]');
    const input = pane.get<HTMLTextAreaElement>('textarea').element;
    await toggle.trigger('click');
    expect(toggle.attributes('aria-expanded')).toBe('true');

    // 回底按钮按下时不转移焦点。
    const focused = document.activeElement;
    const down = new MouseEvent('mousedown', { bubbles: true, cancelable: true, button: 0 });
    pane.get(button).element.dispatchEvent(down);
    expect(down.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(focused);
    expect(el.scrollTop).toBe(200);
    await pane.get(button).trigger('click');
    expect(el.scrollTop).toBe(1100);
    expect(pane.find(button).exists()).toBe(false);
    expect(document.activeElement).not.toBe(input);
    expect(toggle.attributes('aria-expanded')).toBe('false');

    await scroll(200);
    expect(toggle.attributes('aria-expanded')).toBe('false');
    await toggle.trigger('click');
    await nextTick();
    expect(toggle.attributes('aria-expanded')).toBe('true');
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
  expect(useBranchStore().scrollPositions[branch.id].top).toBe(1470);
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
  expect(pane.find(button).exists()).toBe(false);
  await layout(3000);
  expect(el.scrollTop).toBe(2400);
  expect(pane.find(button).exists()).toBe(true);
  expect(jump).not.toHaveBeenCalled();
});

it('生成中定位问题被限制在列表末尾时不会主动恢复跟随', async () => {
  const { pane, el, layout, scroll, send } = await openPane();
  await send();
  await layout(1800);
  await scroll(700);
  const reveal = vi.fn();
  el.scrollTo = reveal;
  useBranchStore().setQuestionHighlight(branch.id, run.message_id);
  await flushPromises();
  expect(reveal).toHaveBeenCalledOnce();
  await scroll(1400);
  await pane.get('[data-message-scroll]').trigger('scrollend');
  await layout(2100);
  expect(el.scrollTop).toBe(1400);
  await scroll(1700);
  await layout(2300);
  expect(el.scrollTop).toBe(1900);
});

it('returns from an earlier disconnected page on submit without loading the gap', async () => {
  const { el, pane, layout } = await openPane();
  const store = useBranchStore();
  const detail = store.branchesById[branch.id];
  detail.total_turns = 100;
  detail.turns[0].position = 5;
  detail.turns.push({
    ...detail.turns[0],
    position: 100,
    question_message_id: 'tail',
    question_version_id: 'tail-version',
    question_text: '最新一问',
  });
  store.reading[branch.id] = 'qv';
  store.setQuestionHighlight(branch.id, 'not-in-page');
  await nextTick();
  expect(el.textContent).not.toContain('最新一问');
  pane.getComponent(Composer).vm.$emit('submitting', branch.id, true);
  await flushPromises();
  expect(store.questionHighlightTarget).toBeNull();
  expect(el.textContent).toContain('最新一问');
  expect(detail.turns).toHaveLength(2);
  await layout(1850);
  expect(el.scrollTop).toBe(1450);
});

it.each([900, 1100])('新一轮直接开始时，只接续已回底的面板，原位置 %i', async (top) => {
  const { el, scroll, layout } = await openPane();
  await scroll(800);
  await scroll(top);
  await addTurn();
  await layout(1760);
  expect(el.scrollTop).toBe(top === 1100 ? 1360 : top);
});

it('resumes only after scrolling back to the bottom, including during submission', async () => {
  const { pane, el, scroll, layout } = await openPane();
  const composer = pane.getComponent(Composer);
  composer.vm.$emit('submitting', branch.id, true);
  await scroll(950);
  await layout(1600);
  expect(el.scrollTop).toBe(950);
  await scroll(1199.5);
  await layout(1720);
  expect(el.scrollTop).toBe(1320);
  await addTurn();
  composer.vm.$emit('submitting', branch.id, false);
  await scroll(1200);
  await layout(1600); // 排版收缩到原位置，未手动回底。
  await layout(1920);
  expect(el.scrollTop).toBe(1200);
  await scroll(1520);
  await layout(2100);
  expect(el.scrollTop).toBe(1700);
});

it('animates toward a moving bottom and yields before the pending user scroll event', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('no-preference'),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  const { el, send, scroll, layout } = await openPane();
  await scroll(500);
  vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
  try {
    await send();
    vi.advanceTimersByTime(32);
    expect(el.scrollTop).toBeGreaterThan(500);
    expect(el.scrollTop).toBeLessThan(1100);
    await layout(2000);
    vi.advanceTimersByTime(1000);
    expect(el.scrollTop).toBeGreaterThanOrEqual(1599);
    await layout(2900);
    vi.advanceTimersByTime(32);
    el.scrollTop = 1200;
    vi.advanceTimersByTime(500);
    expect(el.scrollTop).toBe(1200);
    await scroll(2500);
    await layout(3300);
    vi.advanceTimersByTime(1000);
    expect(el.scrollTop).toBeGreaterThanOrEqual(2899);
  } finally {
    vi.useRealTimers();
  }
});

it('limits the speed and acceleration across a long return, streaming growth and composer resize', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('no-preference') }));
  const { pane, el, content, layout, resizeComposer, scroll, send } = await openPane();
  await layout(4200);
  await scroll(100);
  let bodyHeight = 4144;
  Object.defineProperty(el, 'scrollHeight', {
    get: () => bodyHeight + parseFloat(content.style.paddingBottom),
  });
  vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
  try {
    await send();
    expect(el.scrollTop).toBe(100);
    let previousStep = 0;
    for (let frame = 0; frame < 170; frame++) {
      if (frame === 18) {
        bodyHeight += 760;
        await layout(bodyHeight + 56);
      }
      if (frame === 36) pane.getComponent(Composer).vm.$emit('submitting', branch.id, true);
      if (frame === 85) {
        const before = el.scrollTop;
        await resizeComposer(136);
        expect(el.scrollTop).toBe(before);
      }
      const before = el.scrollTop;
      vi.advanceTimersToNextFrame();
      const step = el.scrollTop - before;
      expect(step).toBeGreaterThanOrEqual(0);
      expect(step).toBeLessThanOrEqual(2600 * 0.016 + 0.001);
      expect(Math.abs(step - previousStep)).toBeLessThanOrEqual(9000 * 0.016 ** 2 + 0.001);
      previousStep = step;
    }
    expect(el.scrollHeight - el.clientHeight - el.scrollTop).toBeLessThanOrEqual(1);

    bodyHeight += 260;
    await layout(bodyHeight + 136);
    const before = el.scrollTop;
    await pane.get('[data-message-scroll]').trigger('wheel', { deltaY: -30 });
    vi.advanceTimersByTime(400);
    expect(el.scrollTop).toBe(before);
  } finally {
    vi.useRealTimers();
  }
});

it('低帧率和整数滚动位置下也能收敛到最后一个像素', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('no-preference') }));
  const { el, send, layout } = await openPane();
  let top = el.scrollTop;
  Object.defineProperty(el, 'scrollTop', {
    get: () => top,
    set: (value: number) => { top = Math.round(value); },
  });
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => frames.push(cb));
  await send();
  await layout(1600);
  const start = performance.now();
  for (let i = 1; frames.length && i <= 35; i++) {
    frames.shift()!(start + i * 32);
  }
  expect(top).toBeGreaterThanOrEqual(1199);
  expect(frames).toHaveLength(0);
});

it('追赶中开键盘只同步补偿视口差，收键盘同帧追加不会从裁剪位置再滚一遍', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('no-preference') }));
  const { el, layout, send, pane } = await openPane();
  vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
  try {
    await send();
    await layout(1660);
    vi.advanceTimersByTime(48);
    const top = el.scrollTop;
    expect(top).toBeGreaterThan(1100);
    expect(top).toBeLessThan(1260);
    Object.defineProperty(el, 'clientHeight', { value: 180, configurable: true });
    await layout(1690); // 视口缩短 220，同时追加 30。
    expect(el.scrollTop).toBe(top + 220);
    await pane.get('[data-message-scroll]').trigger('scroll');
    expect(el.scrollTop).toBe(top + 220);
    expect(pane.find(button).exists()).toBe(false);

    Object.defineProperty(el, 'clientHeight', { value: 400 });
    el.scrollTop = 1290; // 浏览器先按旧内容裁剪。
    await layout(1900);
    expect(el.scrollTop).toBe(top + 220);
    vi.advanceTimersByTime(700);
    expect(el.scrollTop).toBeGreaterThanOrEqual(1499);
  } finally {
    vi.useRealTimers();
  }
});

it('手动回底后，执行预览收起和追加正文在同一帧内仍平滑跟随', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('no-preference') }));
  const { el, content, send, scroll, layout } = await openPane();
  let body = 1444;
  Object.defineProperty(content, 'offsetHeight', {
    get: () => body + parseFloat(content.style.paddingBottom),
  });
  Object.defineProperty(el, 'scrollHeight', {
    get: () =>
      Math.max(content.offsetHeight, parseFloat(content.parentElement!.style.minHeight) || 0),
  });
  vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
  try {
    await send();
    await scroll(900);
    await scroll(1100);
    // 浏览器在两次提交之间做一次布局，按当时可滚范围裁剪，稍后才派发 scroll。
    body -= 28;
    el.scrollTop = Math.min(el.scrollTop, el.scrollHeight - el.clientHeight);
    body += 140;
    await layout(1612);
    expect(el.scrollTop).toBe(1100);
    vi.advanceTimersByTime(32);
    expect(el.scrollTop).toBeGreaterThan(1100);
    expect(el.scrollTop).toBeLessThan(1212);
    vi.advanceTimersByTime(700);
    expect(el.scrollTop).toBeGreaterThanOrEqual(1211);

    // 同样的位移来自用户时，不能被后到的尺寸通知吞掉。
    el.scrollTop -= 28;
    const reading = el.scrollTop;
    body += 120;
    await layout(1732);
    vi.advanceTimersByTime(700);
    expect(el.scrollTop).toBe(reading);
  } finally {
    vi.useRealTimers();
  }
});

it('流式正文突然缩短时平滑收拢，后续增长先消化临时留白', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('no-preference') }));
  const { el, content, layout, send } = await openPane();
  let body = 1444;
  Object.defineProperty(el, 'scrollHeight', {
    get: () => body + parseFloat(content.style.paddingBottom),
  });
  vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
  try {
    await send();
    body -= 100;
    el.scrollTop = 1000;
    await layout(1400);
    expect(el.scrollTop).toBe(1100);
    vi.advanceTimersByTime(32);
    const mid = el.scrollTop;
    expect(mid).toBeGreaterThan(1000);
    expect(mid).toBeLessThan(1100);
    body += 120;
    await layout(1520);
    expect(el.scrollTop).toBe(mid);
    vi.advanceTimersByTime(700);
    expect(el.scrollTop).toBeGreaterThanOrEqual(1119);
    expect(el.scrollHeight).toBe(1520);
  } finally {
    vi.useRealTimers();
  }
});

it('软键盘收起先限制滚动位置，同帧出现新问题时仍跟随，手动上滑后暂停', async () => {
  const { pane, el, layout, scroll } = await openPane();
  pane.getComponent(Composer).vm.$emit('submitting', branch.id, true);
  // 浏览器先按原有内容滚到新底部，新问题撑高正文后才通知 ResizeObserver。
  Object.defineProperty(el, 'clientHeight', { value: 690 });
  el.scrollTop = el.scrollHeight - el.clientHeight;
  await layout(1750);
  expect(el.scrollTop).toBe(1060);
  await addTurn();
  pane.getComponent(Composer).vm.$emit('submitting', branch.id, false);
  await layout(2100);
  expect(el.scrollTop).toBe(1410);
  await scroll(1200);
  await layout(2400);
  expect(el.scrollTop).toBe(1200);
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

it('starts following before the send response and releases the position if submission fails', async () => {
  const { el, pane, layout, scroll } = await openPane();
  await scroll(500);
  const composer = pane.getComponent(Composer);
  composer.vm.$emit('submitting', branch.id, true);
  expect(el.scrollTop).toBe(1100);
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

it.each([1091, 1100])('切回时正文还没撑开，临时底部不覆盖阅读位置 %i', async (top) => {
  const first = await openPane();
  // 视口顶部已滚过最后一轮，只有待发队列等无段落的内容。
  first.el.querySelector('[data-question-version]')!.getBoundingClientRect = () => new DOMRect();
  await first.scroll(300);
  await first.scroll(top);
  first.pane.unmount();

  const { el, layout, scroll } = await openPane(branch.id, 'single', 1350);
  // 浏览器在第一次排版后限制 scrollTop 并派发 scroll，稍后富文本再次增高。
  expect(el.scrollTop).toBe(950);
  await scroll(950);
  await layout(1500);
  expect(el.scrollTop).toBe(top);
  await layout(1800);
  expect(el.scrollTop).toBe(top === 1100 ? 1400 : top);
  // 手动滑动发生在下一次 resize 之前，scroll 事件还没到。
  el.scrollTop = 500;
  await layout(1900);
  expect(el.scrollTop).toBe(500);
});

it('生成中贴底切回，分次排版直接恢复到底部，只有之后的增量平滑跟随', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('no-preference') }));
  const { pane, el, layout, scroll, send } = await openPane();
  await send();
  await scroll(1100);
  const store = useBranchStore();
  store.branchesById.other = { ...structuredClone(branch), id: 'other' };
  await pane.setProps({ branchId: 'other' });
  await flushPromises();
  await layout(400);
  await scroll(0);

  vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
  try {
    await pane.setProps({ branchId: branch.id });
    await flushPromises();
    await layout(540);
    expect(el.scrollTop).toBe(140);
    await pane.get('[data-message-scroll]').trigger('scroll');
    await layout(1900);
    expect(el.scrollTop).toBe(1500);
    await layout(2000);
    vi.advanceTimersByTime(32);
    expect(el.scrollTop).toBeGreaterThan(1500);
    expect(el.scrollTop).toBeLessThan(1600);
    await scroll(850);
    await layout(2300);
    vi.advanceTimersByTime(500);
    expect(el.scrollTop).toBe(850);
  } finally {
    vi.useRealTimers();
  }
});

it('复用面板切回时按段落恢复，上方内容增高补偿位移，下方追加不影响阅读', async () => {
  const { pane, el, layout, scroll } = await openPane();
  const store = useBranchStore();
  const other = structuredClone(branch);
  other.id = 'other';
  other.turns[0].question_message_id = 'other-q';
  other.turns[0].question_version_id = 'other-qv';
  store.branchesById.other = other;
  let paragraphTop = 400;
  function measureParagraph() {
    const paragraph = pane.get<HTMLElement>('.curio-prose > *').element;
    paragraph.getBoundingClientRect = () => new DOMRect(0, paragraphTop - el.scrollTop, 360, 180);
  }
  measureParagraph();
  await scroll(450);
  await pane.setProps({ branchId: other.id });
  await flushPromises();
  await scroll(120);
  await pane.setProps({ branchId: branch.id });
  await flushPromises();
  paragraphTop += 130;
  measureParagraph();
  await layout(1630);
  expect(el.scrollTop).toBe(580);
  await layout(1800);
  expect(el.scrollTop).toBe(580);
  await scroll(310);
  paragraphTop += 80;
  await layout(1880);
  expect(el.scrollTop).toBe(310);
  // 惯性结束后才重新保持正在阅读的段落，新增正文不拉回底部。
  await pane.get('[data-message-scroll]').trigger('scrollend');
  paragraphTop += 60;
  await layout(1940);
  expect(el.scrollTop).toBe(370);
  await layout(2090);
  expect(el.scrollTop).toBe(370);
});

it('keeps saved positions and the two panes independent', async () => {
  useBranchStore().scrollPositions.child = { top: 450, bottom: false };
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
  expect(pane.find(button).exists()).toBe(false);
  await scroll(800);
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
  await pane.get('[data-testid="composer-toggle"]').trigger('click');
  expect(expanded()).toBe(true);
  await pane.setProps({ branchId: 'child' });
  expect(expanded()).toBe(false);
  expect(pane.get<HTMLTextAreaElement>('textarea').element.value).toBe('子分支草稿');
  await pane.setProps({ branchId: branch.id });
  expect(expanded()).toBe(false);
  expect(pane.get<HTMLTextAreaElement>('textarea').element.value).toBe('父分支草稿');
});

it('keeps first-question tools closed on focus and collapses tools after first send', async () => {
  const { pane, expanded } = await openPane();
  const detail = useBranchStore().branchesById[branch.id];
  detail.turns = [];
  await nextTick();
  expect(expanded()).toBe(false);
  const input = pane.get<HTMLTextAreaElement>('textarea').element;
  input.focus();
  await nextTick();
  expect(expanded()).toBe(false);
  await pane.get('[data-testid="composer-toggle"]').trigger('click');
  input.blur();
  await nextTick();
  expect(expanded()).toBe(true);
  input.focus();
  detail.turns = structuredClone(branch.turns);
  await nextTick();
  expect(expanded()).toBe(false);
});

it('keeps tools open on blur and closes only the pane whose conversation was clicked', async () => {
  const parent = await openPane(branch.id, 'parent');
  const child = await openPane('child', 'current');
  const input = child.pane.get<HTMLTextAreaElement>('textarea').element;
  await child.pane.get('[data-testid="composer-toggle"]').trigger('click');
  await child.scroll(0);
  expect(child.expanded()).toBe(true);
  await parent.send();
  await parent.layout(1900);
  expect(parent.expanded()).toBe(false);
  expect(parent.pane.get('[data-testid="composer-stop-button"]').attributes('aria-label')).toBe('停止生成');
  expect(child.expanded()).toBe(true);
  input.blur();
  await nextTick();
  expect(child.expanded()).toBe(true);
  await child.pane.get('[data-message-scroll]').trigger('click');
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
