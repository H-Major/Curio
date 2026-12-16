import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { expect, it, vi } from 'vitest';
import MessageList from '@/components/workspace/MessageList.vue';
import { useBranchStore, useRunStore } from '@/stores';
import type { AnchorRecord, BranchDetail } from '@/types/api';

it('consumes a parent jump once, scrolls once on new turn, and never jumps to bottom during or after completion', async () => {
  setActivePinia(createPinia());
  const store = useBranchStore();
  const runStore = useRunStore();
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
  const jump = vi.fn();
  const previous = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = jump;
  let resize = () => {};
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(cb: () => void) {
        resize = cb;
      }
      observe() {}
      disconnect() {}
    },
  );
  store.jumpHighlightTarget = { branchId: branch.id, versionId: 'v', anchor, timestamp: 1 };
  const wrapper = mount(MessageList, { props: { branch, historicalView: null } });
  try {
    await flushPromises();
    expect(store.jumpHighlightTarget).toBeNull();
    expect(wrapper.find('.curio-anchor-flash').exists()).toBe(true);
    const viewport = wrapper.get('.overflow-y-auto');
    expect(viewport.element.firstElementChild?.className).toContain('pb-52');
    const el = viewport.element as HTMLElement;
    Object.defineProperty(el, 'scrollHeight', { value: 1500, configurable: true });
    Object.defineProperty(el, 'clientHeight', { value: 400, configurable: true });
    el.scrollTo = vi.fn();
    await wrapper.setProps({ branch: structuredClone(branch) });
    resize();
    expect(el.scrollTop).toBe(0);

    // 提交新问题仅触发一次初始定位，不开启生成期间/完毕后的自动跳底
    const updated = structuredClone(branch);
    updated.turns.push({
      ...branch.turns[0],
      question_message_id: 'next',
      answer_versions: [],
      active_answer_version_id: null,
    });
    await wrapper.setProps({ branch: updated });
    expect(el.scrollTo).toHaveBeenCalledOnce();

    // 模拟用户正在浏览某一部分（如 scrollTop = 100），且运行中任务扩展与完成后均不得跳到末尾
    el.scrollTop = 100;
    runStore.applyRunSnapshot({
      run_id: 'r-scroll-1',
      branch_id: 'parent',
      message_id: 'next',
      pending_approval: null,
      updated_at: new Date().toISOString(),
      answer_version_id: 'av-next',
      visible_status: 'running',
      seq: 1,
      text: '长回答段落一',
      error: null,
      model: 'gpt-6-luna',
      effort: 'low',
      status: 'running',
      completed_version_id: null,
    });
    await flushPromises();
    resize();
    await flushPromises();
    expect(el.scrollTop).toBe(100);
    expect(wrapper.find('[data-testid="scroll-to-bottom-button"]').exists()).toBe(true);

    // 回答生成完毕后同样停留在用户当前浏览位置，绝不直接跳转到回答末尾
    runStore.applyRunSnapshot({
      run_id: 'r-scroll-1',
      branch_id: 'parent',
      message_id: 'next',
      pending_approval: null,
      updated_at: new Date().toISOString(),
      answer_version_id: 'av-next',
      visible_status: 'completed',
      seq: 2,
      text: '长回答段落一\n\n长回答末尾',
      error: null,
      model: 'gpt-6-luna',
      effort: 'low',
      status: 'completed',
      completed_version_id: 'av-next',
    });
    await flushPromises();
    resize();
    expect(el.scrollTop).toBe(100);
    expect(el.scrollTo).toHaveBeenCalledOnce();
    expect(jump).toHaveBeenCalledOnce();
  } finally {
    wrapper.unmount();
    HTMLElement.prototype.scrollIntoView = previous;
    vi.unstubAllGlobals();
  }
});
