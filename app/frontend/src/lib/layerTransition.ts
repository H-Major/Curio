import type { BranchNodeSummary } from '@/types/api';

export type LayerTransitionDirection = 'deeper' | 'shallower' | 'none';

export const LAYER_TRANSITION_DURATION_MS = 240;
export const LAYER_TRANSITION_EASING = 'cubic-bezier(0.22, 1, 0.36, 1)';

/**
 * 依据同树内新旧节点的层级深度判定推挤方向：
 * - 更深层（切到子节点/后代）：'deeper'（新窗口从右侧推入，旧窗口向左顶出）
 * - 更浅层（返回父节点/祖先）：'shallower'（新窗口从左侧推入，旧窗口向右顶出）
 * - 同层兄弟、跨树或首次进入：'none'（不触发层级推挤）
 */
export function resolveLayerTransitionDirection(
  fromNode: Pick<BranchNodeSummary, 'depth'> | null | undefined,
  toNode: Pick<BranchNodeSummary, 'depth'> | null | undefined,
  sameTree: boolean,
): LayerTransitionDirection {
  if (!sameTree || !fromNode || !toNode) return 'none';
  if (toNode.depth > fromNode.depth) return 'deeper';
  if (toNode.depth < fromNode.depth) return 'shallower';
  return 'none';
}

/**
 * 计算单层与双层视图下的推挤位移（像素）：
 * - 单层（或单/双层互切）：推动完整工作区宽度
 * - 双层 -> 双层：仅推动新入面板宽度，使保留的共享层无缝滑向对侧
 */
export function computeSlideDistancePx(
  containerWidth: number,
  direction: Exclude<LayerTransitionDirection, 'none'>,
  wasDual: boolean,
  isDual: boolean,
  leftPanePercent: number,
): number {
  if (containerWidth <= 0) return 0;
  if (wasDual && isDual) {
    const clampedLeft = Math.min(70, Math.max(30, leftPanePercent));
    const ratio = direction === 'deeper' ? (100 - clampedLeft) / 100 : clampedLeft / 100;
    return Math.round(containerWidth * ratio);
  }
  return Math.round(containerWidth);
}

export interface TransitionGhost {
  element: HTMLElement;
  syncScroll: () => void;
}

/**
 * 抓取旧工作区的纯静态 DOM 快照用于退场推挤：
 * - 不保留 Vue 响应式与事件绑定，零组件重建开销
 * - 清除 id 与 data-testid，避免干扰 DOM 查询或测试选择器
 * - 记录并还原各滚动容器的 scrollTop / scrollLeft，退场画面 1:1 衔接
 */
export function captureTransitionGhost(sourceEl: HTMLElement): TransitionGhost {
  const scrollables = Array.from(sourceEl.querySelectorAll<HTMLElement>('*')).filter(
    (el) => el.scrollTop !== 0 || el.scrollLeft !== 0,
  );
  const scrollState = scrollables.map((el) => ({
    index: Array.prototype.indexOf.call(sourceEl.querySelectorAll('*'), el),
    top: el.scrollTop,
    left: el.scrollLeft,
  }));

  const clone = sourceEl.cloneNode(true) as HTMLElement;
  clone.removeAttribute('id');
  clone.removeAttribute('data-testid');
  clone.setAttribute('aria-hidden', 'true');
  clone.setAttribute('data-transition-ghost', 'true');

  // 清除克隆树内部可能冲突的 id 与 data-testid
  const descendants = clone.querySelectorAll<HTMLElement>('[id],[data-testid]');
  for (const node of descendants) {
    node.removeAttribute('id');
    node.removeAttribute('data-testid');
  }

  clone.style.position = 'absolute';
  clone.style.inset = '0';
  clone.style.zIndex = '10';
  clone.style.pointerEvents = 'none';
  clone.style.userSelect = 'none';
  clone.style.contain = 'layout paint';
  clone.style.willChange = 'transform, opacity';

  const syncScroll = () => {
    if (scrollState.length === 0) return;
    const cloneAll = clone.querySelectorAll<HTMLElement>('*');
    for (const item of scrollState) {
      const target = cloneAll[item.index];
      if (target) {
        target.scrollTop = item.top;
        target.scrollLeft = item.left;
      }
    }
  };

  return { element: clone, syncScroll };
}

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export interface ActiveSlideTransition {
  cancel: () => void;
}

/**
 * 执行纯 GPU 合成层（translate3d）推挤动效：新窗口滑入并将旧窗口快照顶出。
 * 动画结束或被中断时自动清理克隆层与临时合成提示，平时零常驻开销。
 */
export function playLayerSlideTransition(params: {
  stageEl: HTMLElement;
  contentEl: HTMLElement;
  ghost: TransitionGhost;
  direction: Exclude<LayerTransitionDirection, 'none'>;
  distancePx: number;
  onSettled?: () => void;
}): ActiveSlideTransition {
  const { stageEl, contentEl, ghost, direction, distancePx, onSettled } = params;

  if (
    distancePx <= 0 ||
    prefersReducedMotion() ||
    typeof contentEl.animate !== 'function' ||
    typeof ghost.element.animate !== 'function'
  ) {
    onSettled?.();
    return { cancel: () => undefined };
  }

  let finished = false;
  stageEl.appendChild(ghost.element);
  ghost.syncScroll();

  const enterFromX = direction === 'deeper' ? distancePx : -distancePx;
  const exitToX = direction === 'deeper' ? -distancePx : distancePx;

  contentEl.style.position = 'relative';
  contentEl.style.zIndex = '20';
  contentEl.style.willChange = 'transform';
  contentEl.style.boxShadow = 'var(--shadow-modal)';

  const timing: KeyframeAnimationOptions = {
    duration: LAYER_TRANSITION_DURATION_MS,
    easing: LAYER_TRANSITION_EASING,
    fill: 'none',
  };

  const enterAnim = contentEl.animate(
    [{ transform: `translate3d(${enterFromX}px, 0, 0)` }, { transform: 'translate3d(0, 0, 0)' }],
    timing,
  );

  const exitAnim = ghost.element.animate(
    [
      { transform: 'translate3d(0, 0, 0)', opacity: 1 },
      { transform: `translate3d(${exitToX}px, 0, 0)`, opacity: 0.78 },
    ],
    timing,
  );

  const cleanup = () => {
    if (finished) return;
    finished = true;
    contentEl.style.willChange = '';
    contentEl.style.boxShadow = '';
    contentEl.style.zIndex = '';
    contentEl.style.position = '';
    ghost.element.remove();
    onSettled?.();
  };

  enterAnim.onfinish = cleanup;
  enterAnim.oncancel = cleanup;

  return {
    cancel: () => {
      if (finished) return;
      try {
        enterAnim.cancel();
        exitAnim.cancel();
      } catch {
        // 忽略已结束动画的 cancel 异常
      }
      cleanup();
    },
  };
}
