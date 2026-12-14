import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { expect, it, vi } from 'vitest';
import MessageList from '@/components/workspace/MessageList.vue';
import { useBranchStore } from '@/stores';
import type { AnchorRecord, BranchDetail } from '@/types/api';

it('consumes a parent jump once, follows new replies and respects manual scrolling', async () => {
  setActivePinia(createPinia());
  const store = useBranchStore();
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
    const el = viewport.element as HTMLElement;
    Object.defineProperty(el, 'scrollHeight', { value: 1500 });
    el.scrollTo = vi.fn();
    await wrapper.setProps({ branch: structuredClone(branch) });
    resize();
    expect(el.scrollTop).toBe(0);
    const updated = structuredClone(branch);
    updated.turns.push({
      ...branch.turns[0],
      question_message_id: 'next',
      answer_versions: [],
      active_answer_version_id: null,
    });
    await wrapper.setProps({ branch: updated });
    expect(el.scrollTo).toHaveBeenCalledOnce();
    resize();
    expect(el.scrollTop).toBe(1500);
    el.scrollTop = 100;
    await viewport.trigger('scroll');
    resize();
    expect(el.scrollTop).toBe(100);
    expect(jump).toHaveBeenCalledOnce();
  } finally {
    wrapper.unmount();
    HTMLElement.prototype.scrollIntoView = previous;
    vi.unstubAllGlobals();
  }
});
