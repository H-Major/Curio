import { workspacePinia } from '../workspaceAccount';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import type { MessageVersionDetail } from '@/types/api';

const version: MessageVersionDetail = {
  id: 'v2',
  message_id: 'a',
  branch_id: 'b',
  role: 'assistant',
  version_index: 2,
  raw_text: '**回答**\n下一行',
  normalized_text: '回答\n下一行',
  normalization_version: 1,
  harness_id: 'codex',
  model: 'saved-model',
  effort: 'low',
  search_enabled: true,
  status: 'completed',
  error: null,
  run_id: 'r',
  created_at: '2026-12-18T16:32:00Z',
  anchors: [],
};
const older = { ...version, id: 'v1', version_index: 1, raw_text: '旧回答' };

function render(versions = [version]) {
  return mount(MessageBubble, {
    attachTo: document.body,
    props: {
      branchId: version.branch_id,
      questionMessageId: 'q',
      questionText: '问题',
      questionCreatedAt: version.created_at,
      version,
      allVersions: versions,
      canRegenerate: true,
      isLastTurn: true,
    },
  });
}

enableAutoUnmount(afterEach);
beforeEach(() => setActivePinia(workspacePinia()));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('操作图标位于回答卡片外，复制当前版本原文，直接重新回答使用节点组合', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('navigator', { clipboard: { writeText } });
  vi.spyOn(useBranchStore(), 'combo').mockReturnValue({
    harnessId: 'codex',
    model: 'next-model',
    effort: 'high',
  });
  const view = render();
  const card = view.get('[data-answer-card]');
  const actions = view.get('[data-testid="answer-actions"]');
  expect(card.element.nextElementSibling).toBe(actions.element);
  expect(actions.text()).toBe('');
  for (const name of ['复制', '详情', '重新回答']) {
    const button = actions.get(`button[aria-label="${name}"]`);
    expect(button.find('svg').exists()).toBe(true);
  }
  expect(actions.find('[aria-label="上一版本"]').exists()).toBe(false);
  await actions.get('[aria-label="复制"]').trigger('click');
  await flushPromises();
  expect(writeText).toHaveBeenCalledWith(version.raw_text);
  expect(view.emitted('regenerate')).toBeUndefined();
  await actions.get('[aria-label="重新回答"]').trigger('click');
  expect(view.emitted('regenerate')).toEqual([
    [
      {
        model: 'next-model',
        effort: 'high',
        responseVerbosity: useSettingsStore().globalSettings.response_verbosity,
      },
    ],
  ]);
});

it('详情显示回答时的组合，切换到只读旧版会收起浮层并保留版本切换', async () => {
  const view = render([older, version]);
  const details = view.get('button[aria-label="详情"]');
  await details.trigger('click');
  const dialog = () => document.querySelector('[role="dialog"][aria-label="回答详情"]');
  await vi.waitFor(() => expect(dialog()?.textContent).toContain('saved-model'));
  expect(dialog()?.textContent).toContain('low');
  expect(dialog()?.textContent).toContain('v2');
  expect(details.attributes('aria-expanded')).toBe('true');
  expect(view.get('[aria-label="下一版本"]').attributes('disabled')).toBeDefined();
  await view.get('[aria-label="上一版本"]').trigger('click');
  expect(view.emitted('switch-version')).toEqual([['v1']]);
  await view.setProps({ version: older, isHistoricalMode: true });
  expect(dialog()).toBeNull();
  expect(view.get('button[aria-label="详情"]').attributes('aria-expanded')).toBe('false');
  expect(view.find('[aria-label="重新回答"]').exists()).toBe(false);
  expect(view.find('[aria-label="换个模型重新回答"]').exists()).toBe(false);
  expect(view.get('[aria-label="上一版本"]').attributes('disabled')).toBeDefined();
  await view.get('[aria-label="下一版本"]').trigger('click');
  expect(view.emitted('switch-version')?.at(-1)).toEqual(['v2']);
});

it('受保护、未完成或分支忙碌时，重新回答和改选模型两个入口同步隐藏', async () => {
  const view = render();
  const regenerate = () =>
    view.findAll('button[aria-label="重新回答"], button[aria-label="换个模型重新回答"]');
  await view.setProps({ canRegenerate: false });
  expect(regenerate()).toHaveLength(0);
  await view.setProps({ canRegenerate: true, version: { ...version, status: 'interrupted' } });
  expect(regenerate()).toHaveLength(0);
  expect(view.get('[data-answer-card]').text()).toContain('重新发送');
  await view.setProps({ version: { ...version, raw_text: '', status: 'running' } });
  expect(regenerate()).toHaveLength(0);
  expect(view.get('[aria-label="复制"]').attributes('disabled')).toBeDefined();
  await view.setProps({ version });
  expect(regenerate()).toHaveLength(2);
  useRunStore().applyRunSnapshot({
    run_id: 'busy',
    branch_id: version.branch_id,
    message_id: 'new-question',
    answer_version_id: 'new-answer',
    visible_status: 'running',
    status: 'running',
    text: '',
    model: 'next-model',
    effort: 'low',
    seq: 1,
    updated_at: '',
    error: null,
    pending_approval: null,
    completed_version_id: null,
  });
  await flushPromises();
  expect(regenerate()).toHaveLength(0);
  expect(view.find('[aria-label="复制"]').exists()).toBe(true);
});
