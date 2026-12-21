import { workspacePinia } from '../workspaceAccount';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import PanoramaOverlay from '@/components/panorama/PanoramaOverlay.vue';
import {
  computeCollapseToDepthSet,
  computeFitViewport,
  computeHorizontalTreeLayout,
  getAncestorIdSet,
} from '@/engine/panoramaLayout';
import { formatExcerpt, makeExcerpt, projectBranchPreview } from '@/lib/branchPreview';
import { useBranchStore, useRunStore, useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

function makeNode(
  id: string,
  title: string,
  depth: number,
  parentId: string | null,
): BranchNodeSummary {
  return {
    id,
    tree_id: 't1',
    parent_branch_id: parentId,
    source_message_version_id: parentId ? `v-${parentId}` : null,
    title,
    depth,
    created_at: '2026-12-14T00:00:00.000Z',
    updated_at: '2026-12-14T00:00:00.000Z',
    active_run: null,
    last_visible_status: 'completed',
  };
}

describe('panorama layout engine and preview projection', () => {
  it('computes non-overlapping horizontal layout, bezier edges, collapsed descendant counts, and manual offsets', () => {
    const branches = [
      makeNode('r', '根节点', 0, null),
      makeNode('a', '子节点 A', 1, 'r'),
      makeNode('b', '子节点 B', 1, 'r'),
      makeNode('a1', '孙节点 A1', 2, 'a'),
      makeNode('a2', '孙节点 A2', 2, 'a'),
    ];

    const full = computeHorizontalTreeLayout(branches);
    expect(full.nodes).toHaveLength(5);
    expect(full.edges).toHaveLength(4);
    expect(full.nodesById.a.x).toBeGreaterThan(full.nodesById.r.x);
    expect(full.nodesById.a1.x).toBeGreaterThan(full.nodesById.a.x);
    expect(full.nodesById.b.y).toBeGreaterThan(full.nodesById.a2.y);
    expect(full.edges[0].path).toMatch(/^M .+ C .+$/);

    // 折叠节点 a 后，隐藏 a1 与 a2，并在 a 上标注隐藏后代数 2
    const collapsed = computeHorizontalTreeLayout(branches, {
      collapsedIds: new Set(['a']),
      manualOffsets: { b: { dx: 30, dy: -15 } },
    });
    expect(collapsed.nodes).toHaveLength(3);
    expect(collapsed.nodesById.a.isCollapsed).toBe(true);
    expect(collapsed.nodesById.a.hiddenDescendantCount).toBe(2);
    expect(collapsed.nodesById.b.x).toBe(full.nodesById.b.x + 30);

    // 祖先路径集合与折叠到第 N 层计算
    const anc = getAncestorIdSet(branches, 'a2');
    expect(Array.from(anc).sort()).toEqual(['a', 'a2', 'r']);
    const collapseL1 = computeCollapseToDepthSet(branches, 0);
    expect(collapseL1.has('r')).toBe(true);

    const fit = computeFitViewport(full.bounds, 1280, 800, 80);
    expect(fit.scale).toBeGreaterThanOrEqual(0.2);
    expect(fit.scale).toBeLessThanOrEqual(1.15);
  });

  it('truncates preview excerpts by Unicode code points and projects BranchDetail cleanly', () => {
    const e1 = makeExcerpt('  hello   世界🌍测试  ', 8);
    expect(e1).toEqual({ text: 'hello 世界', truncated: true });
    expect(formatExcerpt(e1)).toBe('hello 世界…');

    const e2 = makeExcerpt('短文本', 10);
    expect(e2).toEqual({ text: '短文本', truncated: false });
    expect(formatExcerpt(e2)).toBe('短文本');

    const preview = projectBranchPreview(
      {
        id: 'b1',
        tree_id: 't1',
        parent_branch_id: null,
        title: '根分支',
        revision: 3,
        session_generation: 1,
        current_tip_version_id: 'v1',
        source: null,
        active_run: null,
        turns: [
          {
            question_message_id: 'q1',
            question_version_id: 'qv1',
            question_text: '什么是尾调用优化？',
            question_created_at: '2026-12-14T00:00:00.000Z',
            can_regenerate: true,
            regenerate_disabled_reason: null,
            active_answer_version_id: 'v1',
            answer_versions: [
              {
                id: 'v1',
                message_id: 'q1',
                branch_id: 'b1',
                role: 'assistant',
                version_index: 1,
                raw_text: '尾调用优化通过复用当前栈帧避免栈溢出。',
                normalized_text: '尾调用优化通过复用当前栈帧避免栈溢出。',
                normalization_version: 1,
                model: 'gpt-6-luna',
                effort: 'low',
                search_enabled: true,
                status: 'completed',
                error: null,
                run_id: 'r1',
                created_at: '2026-12-14T00:00:00.000Z',
                anchors: [],
              },
            ],
          },
        ],
      },
      null,
      3,
    );
    expect(preview.source_quote).toBeNull();
    expect(preview.first_turn?.question.text).toBe('什么是尾调用优化？');
    expect(preview.latest_turn?.question_message_id).toBe('q1');
  });
});

describe('PanoramaOverlay component interactions', () => {
  let mock: MockCurioServer;

  beforeEach(() => {
    localStorage.clear();
    setActivePinia(workspacePinia());
    mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
  });

  afterEach(() => {
    useRunStore().disposeWs();
    setTransportForTest(null);
  });

  it('supports hover ancestor highlight & preview, click preview & double-click enter, collapsible search, collapse/expand, context menu, and viewport persistence', async () => {
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const trees = await treeStore.fetchTrees();
    const treeDetail = await treeStore.loadTree(trees[0].id);
    const rootBranch = treeDetail.branches.find((b) => b.parent_branch_id === null)!;
    const childBranch = treeDetail.branches.find((b) => b.parent_branch_id === rootBranch.id)!;
    const grandChild = treeDetail.branches.find((b) => b.parent_branch_id === childBranch.id)!;

    const host = document.createElement('div');
    document.body.appendChild(host);

    const wrapper = mount(PanoramaOverlay, {
      attachTo: host,
      props: {
        open: true,
        treeId: treeDetail.id,
        activeBranchId: childBranch.id,
      },
      global: {
        stubs: {
          Teleport: { template: '<div><slot /></div>' },
          Transition: { template: '<div><slot /></div>' },
        },
      },
    });
    await flushPromises();

    // 1. 全景图渲染全部节点并高亮当前节点；未悬停时当前节点祖先不使用主题色轮廓，祖先连线使用浅主题色
    expect(wrapper.find('[data-testid="panorama-overlay"]').exists()).toBe(true);
    const currentNodeEl = wrapper.get(`[data-testid="panorama-node-${childBranch.id}"]`);
    const ancestorRootEl = wrapper.get(`[data-testid="panorama-node-${rootBranch.id}"]`);
    expect(currentNodeEl.attributes('data-current')).toBe('true');
    expect(ancestorRootEl.classes()).toContain('border-[var(--border-default)]');
    expect(ancestorRootEl.classes()).not.toContain('border-[var(--accent-primary)]/50');
    const currentAncestorEdge = wrapper.get(`path[data-edge-id="${rootBranch.id}->${childBranch.id}"]`);
    expect(currentAncestorEdge.attributes('data-edge-tone')).toBe('current');
    expect(currentAncestorEdge.attributes('stroke')).toBe('var(--accent-primary)');
    expect(Number(currentAncestorEdge.attributes('stroke-opacity'))).toBeLessThan(0.6);
    expect(wrapper.find('[data-testid="panorama-minimap"]').exists()).toBe(true);

    // 2. 折叠式快速搜索：默认折叠，点击展开后实时高亮匹配节点，清空收回
    const searchBox = wrapper.get('[data-testid="panorama-search-box"]');
    expect(searchBox.attributes('data-expanded')).toBe('false');
    await wrapper.get('[data-testid="panorama-search-toggle"]').trigger('click');
    await flushPromises();
    expect(searchBox.attributes('data-expanded')).toBe('true');

    await wrapper.get('[data-testid="panorama-search-input"]').setValue(grandChild.title.slice(0, 3));
    await flushPromises();
    expect(wrapper.get('[data-testid="panorama-search-count"]').text()).toMatch(/^1\/\d+$/);
    expect(wrapper.get(`[data-testid="panorama-node-${grandChild.id}"]`).attributes('data-matched')).toBe(
      'true',
    );

    await wrapper.get('[data-testid="panorama-search-input"]').trigger('keydown', { key: 'Escape' });
    await flushPromises();
    expect(searchBox.attributes('data-expanded')).toBe('false');

    // 3. 悬停节点：高亮祖先路径并降暗非路径节点，浮出完整标题与首问预览
    await branchStore.fetchBranchPreview(grandChild.id);
    const grandEl = wrapper.get(`[data-testid="panorama-node-${grandChild.id}"]`);
    await grandEl.trigger('mouseenter');
    await flushPromises();
    expect(grandEl.attributes('data-dimmed')).toBe('false');
    expect(wrapper.get(`[data-testid="panorama-node-${rootBranch.id}"]`).attributes('data-dimmed')).toBe(
      'false',
    );
    // 悬停时祖先卡片保持主题色轮廓，且悬停祖先连线恢复高饱和主题色
    expect(wrapper.get(`[data-testid="panorama-node-${rootBranch.id}"]`).classes()).toContain(
      'border-[var(--accent-primary)]/50',
    );
    const hoveredEdge = wrapper.get(`path[data-edge-id="${rootBranch.id}->${childBranch.id}"]`);
    expect(hoveredEdge.attributes('data-edge-tone')).toBe('hover');
    expect(Number(hoveredEdge.attributes('stroke-opacity'))).toBeGreaterThan(0.8);
    expect(wrapper.find('[data-testid="panorama-hover-card"]').exists()).toBe(true);
    expect(wrapper.get('[data-testid="panorama-hover-card"]').text()).toContain(grandChild.title);
    await grandEl.trigger('mouseleave');

    // 4. 单击节点打开轻量预览卡片（展示来源引文、最近问答与进入对话按钮）
    await grandEl.trigger('click');
    await flushPromises();
    const previewCard = wrapper.get('[data-testid="panorama-preview-card"]');
    expect(previewCard.text()).toContain(grandChild.title);
    expect(previewCard.find('[data-testid="panorama-enter-branch"]').exists()).toBe(true);

    // 5. 节点右侧折叠圆钮折叠子树并显示隐藏后代数，再全部展开
    const collapseBtn = wrapper.get(`[data-testid="panorama-collapse-${childBranch.id}"]`);
    await collapseBtn.trigger('click');
    await flushPromises();
    expect(wrapper.find(`[data-testid="panorama-node-${grandChild.id}"]`).exists()).toBe(false);
    expect(collapseBtn.text()).toMatch(/^\+\d+$/);

    await wrapper.get('[data-testid="panorama-expand-all"]').trigger('click');
    await flushPromises();
    expect(wrapper.find(`[data-testid="panorama-node-${grandChild.id}"]`).exists()).toBe(true);

    // 6. 右键菜单：非根分支同时提供重命名与红色警示删除；根分支提供整树删除
    await wrapper.get(`[data-testid="panorama-node-${childBranch.id}"]`).trigger('contextmenu');
    await flushPromises();
    expect(wrapper.find('[data-testid="panorama-ctx-rename"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="panorama-ctx-delete"]').exists()).toBe(true);
    await wrapper.get('[data-testid="panorama-ctx-delete"]').trigger('click');
    expect(wrapper.emitted('delete-branch')?.[0]?.[0]).toMatchObject({ id: childBranch.id });

    await wrapper.get(`[data-testid="panorama-node-${rootBranch.id}"]`).trigger('contextmenu');
    await flushPromises();
    expect(wrapper.find('[data-testid="panorama-ctx-rename"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="panorama-ctx-delete"]').exists()).toBe(true);

    // 7. 缩放并持久化视口，双击节点触发关闭并跳转进入对话
    await wrapper.get('button[aria-label="放大画布"]').trigger('click');
    await flushPromises();
    const savedScaleText = wrapper.get('[data-testid="panorama-scale-label"]').text();

    await wrapper.get(`[data-testid="panorama-node-${grandChild.id}"]`).trigger('dblclick');
    await flushPromises();
    expect(wrapper.emitted('select-branch')).toEqual([[grandChild.id]]);
    expect(wrapper.emitted('update:open')).toContainEqual([false]);

    // 8. 重新打开同一棵树：恢复上次保存的缩放比例
    await wrapper.setProps({ open: false });
    await flushPromises();
    await wrapper.setProps({ open: true });
    await flushPromises();
    expect(wrapper.get('[data-testid="panorama-scale-label"]').text()).toBe(savedScaleText);

    // 9. 按 Esc 关闭全景图
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await flushPromises();
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false]);

    wrapper.unmount();
    host.remove();
  });
});
