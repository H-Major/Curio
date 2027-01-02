import {
  inject,
  nextTick,
  onBeforeUnmount,
  onMounted,
  provide,
  ref,
  watch,
  type InjectionKey,
  type Ref,
} from 'vue';
import {
  advanceScroll,
  bottomOf,
  movedByReader,
  rebaseViewport,
  type ScrollLayout,
  type ScrollMotion,
} from '@/lib/conversationScroll';
import { firstVisible, positionTop, type MessagePosition } from '@/lib/messagePosition';
import { useBranchStore } from '@/stores/branch';
import type { BranchDetail } from '@/types/api';
import { useMessagePages } from './useMessagePages';
import { useReadingGutter } from './useReadingGutter';
import { runDetailsMotionKey } from './useRunDetailsMotion';
import { settingsVisibleKey } from './useSettingsNavigation';

type Reveal = (target: HTMLElement, block: 'center' | 'start') => void;
export const revealMessageKey: InjectionKey<Reveal> = Symbol('revealMessage');

type Stationary = 'rest' | 'reading' | 'revealing';
type Mode = Stationary | (ScrollMotion & { release: boolean; restoredTop?: number });

/** 一个面板只有一个滚动写入点。分页和来源负责选目标，布局与动画共用已提交的位置。 */
export function useConversationViewport(
  branch: () => BranchDetail,
  historical: Ref<boolean>,
  firstQuestion: Ref<boolean>,
  awaitingAnswer: Ref<boolean>,
  locating: Ref<boolean>,
) {
  const store = useBranchStore();
  const { scrollContainer, gutter } = useReadingGutter();
  const contentFrame = ref<HTMLElement | null>(null);
  const conversation = ref<HTMLElement | null>(null);
  const composerArea = ref<HTMLElement | null>(null);
  const showBottomButton = ref(false);
  const smooth = window.matchMedia?.('(prefers-reduced-motion: no-preference)');
  let mode: Mode = 'rest';
  let previous: ScrollLayout | undefined;
  let frame: number | undefined;
  let lastFrame: number | undefined;
  let detailsMotion: Animation | undefined;
  let backgroundPosition: MessagePosition | undefined;
  let reservedHeight = 0;
  let recovery = 0;
  let inset = 0;

  function write(el: HTMLElement, top: number) {
    el.scrollTop = top;
    return el.scrollTop;
  }

  function setPadding(extra: number) {
    recovery = extra;
    const content = conversation.value;
    if (!content) return;
    const value = historical.value ? '' : `${inset + recovery}px`;
    if (content.style.paddingBottom !== value) content.style.paddingBottom = value;
  }

  // 执行预览收起、状态行和新正文可能在同一帧分次提交。外层保住上次高度，
  // 内层仍按自然高度排版并触发 ResizeObserver，避免浏览器先裁剪再误判为上滑。
  function reserveHeight(height: number) {
    const outer = contentFrame.value;
    if (!outer || reservedHeight === height) return;
    reservedHeight = height;
    outer.style.minHeight = height ? `${height}px` : '';
  }

  function stop(next: Stationary) {
    if (frame !== undefined) cancelAnimationFrame(frame);
    frame = lastFrame = undefined;
    reserveHeight(0);
    if (recovery) setPadding(0);
    mode = next;
  }

  const following = () => typeof mode === 'object';
  const pages = useMessagePages(branch, scrollContainer, historical, locating, {
    following,
    finishReveal: () => {
      if (mode === 'revealing') mode = 'reading';
    },
    pause: () => {
      stop('reading');
      backgroundPosition = undefined;
      update();
    },
    restore: write,
  });
  const hasAfter = pages.after;

  function follow(release = !awaitingAnswer.value, restoredTop?: number) {
    pages.cancel();
    backgroundPosition = undefined;
    mode = { velocity: 0, remainder: 0, release, restoredTop };
  }

  function resumeAtBottom() {
    const el = scrollContainer.value;
    if (!el || !awaitingAnswer.value || hasAfter.value || locating.value) return;
    const position = pages.pinned();
    if (position?.bottom) follow(false, Math.max(position.top, el.scrollTop));
    // 上一轮已停稳，下一轮可能没有本栏的发送事件。按新内容出现前的位置判断。
    else if (!position && mode === 'rest' && previous && bottomOf(previous) - previous.top <= 1)
      follow(false);
  }

  // 支持未挂载排版引擎的宿主。浏览器中只移动当前面板，避免页面与另一栏一起滚。
  provide(revealMessageKey, (target, block) => {
    const el = scrollContainer.value;
    if (!el?.contains(target)) return;
    pages.cancel();
    // 原生定位也会触发 scroll。即使目标被浏览器限制在末尾，也不能恢复跟随。
    stop('revealing');
    backgroundPosition = undefined;
    const behavior = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      ? 'instant'
      : 'smooth';
    if (!el.scrollTo) {
      target.scrollIntoView?.({ block, behavior });
      return;
    }
    const bounds = target.getBoundingClientRect();
    const offset =
      block === 'center'
        ? (el.clientHeight - inset - bounds.height) / 2
        : parseFloat(getComputedStyle(target).scrollMarginTop) || 0;
    el.scrollTo({
      top: el.scrollTop + bounds.top - el.getBoundingClientRect().top - offset,
      behavior,
    });
  });

  provide(runDetailsMotionKey, (motion) => {
    detailsMotion = motion;
    const finish = () => {
      if (detailsMotion !== motion) return;
      detailsMotion = undefined;
      if (typeof mode === 'object' && mode.release) update();
    };
    void motion.finished.then(finish, finish);
  });

  function buttonVisible(atBottom: boolean) {
    if (hasAfter.value) return true;
    if (atBottom || following()) return false;
    if (historical.value) return true;
    const last = conversation.value?.lastElementChild;
    let turn = last?.hasAttribute('data-pending') ? last.previousElementSibling : last;
    const composer = composerArea.value;
    if (!composer) return false;
    if (turn?.hasAttribute('data-question-queue')) {
      const queued = turn.querySelectorAll(':scope > [data-queue-item]');
      if (queued.length)
        return (
          queued[queued.length - 1].getBoundingClientRect().bottom >
          composer.getBoundingClientRect().top
        );
      turn = turn.previousElementSibling;
    }
    if (!turn) return false;
    const card = turn.querySelector('[data-answer-card]');
    if (!branch().turns.length && !card) return false;
    return (card ?? turn).getBoundingClientRect().bottom > composer.getBoundingClientRect().top;
  }

  function measure(el: HTMLElement, content: HTMLElement): ScrollLayout {
    const height = el.clientHeight;
    let extent = el.scrollHeight;
    // 浏览器将短对话的 scrollHeight 补足一屏，需另测实际内容以免把空白也向上推。
    if (extent <= height && content.offsetHeight) {
      const style = getComputedStyle(el);
      extent =
        content.offsetHeight + parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    }
    return { height, extent: extent - recovery, inset, top: el.scrollTop };
  }

  function schedule() {
    if (frame !== undefined) return;
    lastFrame ??= performance.now();
    frame = requestAnimationFrame(step);
  }

  function step(now: number) {
    frame = undefined;
    const elapsed = now - (lastFrame ?? now);
    lastFrame = now;
    update(false, elapsed);
  }

  function move(el: HTMLElement, layout: ScrollLayout, elapsed?: number) {
    const bottom = bottomOf(layout);
    const animate = smooth?.matches && !document.hidden;
    const resized = previous && previous.height !== layout.height;
    let top = layout.top;
    if (previous && resized) {
      top = rebaseViewport(previous, layout);
    }
    // 正文突然收缩时浏览器会先裁剪 scrollTop。在绘制前补回差额，后续增长优先
    // 消化它。输入区、键盘、详情自身的连续动画不再叠加第二段收缩动画。
    if (
      animate &&
      previous &&
      !resized &&
      !detailsMotion &&
      previous.inset === inset &&
      previous.top > bottom + 1 &&
      typeof mode === 'object'
    ) {
      // 整轮替换时，不能为了保持旧位置让整屏只剩空白。
      const gap = Math.min(previous.top - bottom, Math.max(0, layout.height - inset) / 2);
      const remaining = gap * Math.exp(-Math.max(0, elapsed ?? 0) / 55);
      top = bottom + (remaining <= 1 ? 0 : Math.floor(remaining));
      setPadding(top - bottom);
    } else if (recovery) {
      setPadding(0);
      top = Math.min(top, bottom);
    }

    if (typeof mode === 'object') {
      // 切回时正文可能分几次排版，浏览器会把已读位置裁到临时底部。
      // 补回这部分高度属于恢复定位，不能从被裁剪的位置播放回底动画。
      const restoring =
        mode.restoredTop !== undefined &&
        !recovery &&
        previous &&
        bottomOf(previous) + 1 < mode.restoredTop &&
        bottom > bottomOf(previous);
      if (!animate || restoring) top = bottom;
      if (elapsed !== undefined && bottom - top > 1) {
        const step = advanceScroll(mode, { ...layout, top }, elapsed);
        mode.velocity = step.velocity;
        top = step.top;
      }
    }
    if (top !== layout.top) layout.top = write(el, top);
    if (typeof mode !== 'object') return;
    if (recovery || bottom - layout.top > 1) {
      mode.remainder = top - layout.top;
      schedule();
    } else {
      if (frame !== undefined) cancelAnimationFrame(frame);
      frame = lastFrame = undefined;
      mode.velocity = mode.remainder = 0;
      if (mode.release && !detailsMotion) stop('rest');
    }
  }

  // scroll、ResizeObserver、Vue 提交和动画可能以不同顺序到达，共用一次几何判定。
  function update(scrolled = false, elapsed?: number) {
    const el = scrollContainer.value;
    const content = conversation.value;
    if (!el || !content || firstQuestion.value || !el.clientHeight) return;
    // 确实缩短时，先释放高度限制，再由原有收缩动画处理实际差额。
    if (reservedHeight && content.offsetHeight < reservedHeight) reserveHeight(0);
    const layout = measure(el, content);
    const bottom = bottomOf(layout);
    const pinned = pages.pinned();
    const restricted = hasAfter.value || locating.value || historical.value || pinned;
    const moved =
      previous && movedByReader(previous, { ...layout, extent: layout.extent + recovery });
    if (restricted) stop(pinned?.bottom ? 'rest' : 'reading');
    else if (mode !== 'revealing' && moved && bottom - layout.top > 1) stop('reading');
    if (!restricted && mode !== 'revealing') {
      if (
        scrolled &&
        previous &&
        layout.top > previous.top &&
        bottom - layout.top <= 1 &&
        !following()
      ) {
        if (awaitingAnswer.value) follow();
        else mode = 'rest';
      }
      const wasAtEnd = previous && bottomOf(previous) - previous.top <= 1;
      if (following() || (mode === 'rest' && wasAtEnd && !moved)) move(el, layout, elapsed);
    }
    if (following() && !recovery && !detailsMotion) reserveHeight(content.offsetHeight);
    previous = layout;
    showBottomButton.value = buttonVisible(bottom - layout.top <= 1);
  }

  async function returnToBottom() {
    const id = branch().id;
    const el = scrollContainer.value;
    const content = conversation.value;
    if (!el || !content || locating.value) return;
    if (!following() || (previous && movedByReader(previous, measure(el, content)))) {
      // 停止尚未结束的来源定位，保留主动发送时的实际位置。
      write(el, el.scrollTop);
      previous = undefined;
      follow();
    }
    const requested = mode;
    if (hasAfter.value) {
      delete store.reading[id];
      await nextTick();
      if (requested !== mode || id !== branch().id || el !== scrollContainer.value) return;
    }
    update();
  }

  function syncLayout() {
    if (firstQuestion.value) {
      previous = undefined;
      return;
    }
    const el = scrollContainer.value;
    const area = composerArea.value;
    if (!el || !area || !el.clientHeight) return;
    const height = historical.value ? 0 : Math.ceil(area.getBoundingClientRect().height);
    if (
      height !== inset &&
      mode === 'rest' &&
      !historical.value &&
      !pages.pinned() &&
      !hasAfter.value &&
      !locating.value &&
      el.scrollHeight - el.clientHeight - el.scrollTop <= 1
    ) {
      follow(true);
    }
    inset = height;
    setPadding(recovery);
    if (backgroundPosition) write(el, positionTop(el, backgroundPosition));
    pages.adjust();
    update();
  }

  function handleScroll() {
    if (pages.pinned()) {
      if (previous?.height !== scrollContainer.value?.clientHeight) syncLayout();
      return;
    }
    update(true);
    pages.scroll();
    const selection = store.activeSelection;
    if (selection?.branchId === branch().id && !selection.editingQuote)
      store.clearActiveSelection();
  }

  watch(
    () => branch().id,
    (id, _, cleanup) => {
      store.setQueueFollow(id, () => {
        const el = scrollContainer.value;
        return (
          !!el &&
          !document.hidden &&
          !historical.value &&
          !hasAfter.value &&
          (following() ||
            (mode === 'rest' && el.scrollHeight - el.clientHeight - el.scrollTop <= 1))
        );
      });
      cleanup(() => store.setQueueFollow(id));
    },
    { immediate: true },
  );

  const settings = inject(settingsVisibleKey, null);
  const hidden = ref(document.hidden);
  function visibilityChanged() {
    hidden.value = document.hidden;
  }
  watch(
    () => hidden.value || !!settings?.value,
    (open) => {
      const el = scrollContainer.value;
      if (el && backgroundPosition) write(el, positionTop(el, backgroundPosition));
      backgroundPosition = undefined;
      if (!el || !open || locating.value || following() || pages.pinned()) return;
      const bottom = mode === 'rest' && el.scrollHeight - el.clientHeight - el.scrollTop <= 1;
      backgroundPosition = {
        top: el.scrollTop,
        bottom,
        anchor: bottom ? undefined : firstVisible(el),
      };
    },
  );

  watch(locating, (jumping) => {
    if (jumping) stop('reading');
  });
  watch(hasAfter, () => update(), { flush: 'post' });
  watch(
    awaitingAnswer,
    (pending) => {
      if (pending) resumeAtBottom();
      if (typeof mode !== 'object') return;
      mode.release = !pending;
      syncLayout();
    },
    { flush: 'post' },
  );

  watch(
    [() => branch().id, historical],
    ([, history], _, cleanup) => {
      const current = scrollContainer.value;
      if (mode === 'revealing' && current) write(current, current.scrollTop);
      stop('rest');
      backgroundPosition = undefined;
      previous = undefined;
      detailsMotion = undefined;
      if (locating.value) return;
      let cancelled = false;
      cleanup(() => {
        cancelled = true;
      });
      void nextTick(() => {
        const el = scrollContainer.value;
        if (!el || cancelled || locating.value) return;
        if (history) write(el, 0);
        else {
          pages.restore();
          resumeAtBottom();
        }
        update();
      });
    },
    { immediate: true },
  );

  let observer: ResizeObserver | undefined;
  onMounted(() => {
    document.addEventListener('visibilitychange', visibilityChanged);
    if (!conversation.value || !scrollContainer.value || typeof ResizeObserver === 'undefined')
      return;
    syncLayout();
    observer = new ResizeObserver(syncLayout);
    observer.observe(conversation.value);
    observer.observe(scrollContainer.value);
    if (composerArea.value) observer.observe(composerArea.value);
  });

  onBeforeUnmount(() => {
    document.removeEventListener('visibilitychange', visibilityChanged);
    stop('rest');
    observer?.disconnect();
  });

  return {
    pages,
    scrollContainer,
    gutter,
    conversation,
    contentFrame,
    composerArea,
    showBottomButton,
    handleScroll,
    returnToBottom,
  };
}
