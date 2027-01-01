import { firstVisible, positionTop, type MessagePosition } from '@/lib/messagePosition';
import { recoverRead } from '@/lib/readRecovery';
import { touchAxis } from '@/lib/touchAxis';
import { computed, nextTick, onBeforeUnmount, ref, watch, type Ref } from 'vue';
import { turnCount, visibleRange, type Direction } from '@/engine/branchSync';
import { useBranchStore } from '@/stores/branch';
import type { BranchDetail } from '@/types/api';
import { useWaitPhase } from './useWaitPhase';

/** Intent, layout correction and errors are private to this scroll container. */
export function useMessagePages(
  branch: () => BranchDetail,
  el: Ref<HTMLElement | null>,
  historical: Ref<boolean>,
  locating: Ref<boolean>,
  viewport: {
    pause: () => void;
    finishReveal: () => void;
    following: () => boolean;
    restore: (el: HTMLElement, top: number) => void;
  },
) {
  const store = useBranchStore();
  const turns = computed(() => visibleRange(branch(), store.reading[branch().id]));
  const inherited = computed(() =>
    historical.value ? undefined : store.switchHistory[branch().id],
  );
  const localBefore = computed(() => !historical.value && (turns.value[0]?.position ?? 1) > 1);
  const before = computed(() => localBefore.value || !!inherited.value?.before);
  const after = computed(
    () => !historical.value && (turns.value.at(-1)?.position ?? Infinity) < turnCount(branch()),
  );
  const loading = ref<{ direction: Direction; started: number }>();
  const phase = useWaitPhase(() => loading.value?.started);
  const failed = ref<Partial<Record<Direction, boolean>>>({});
  let generation = 0;
  let positionRevision = 0;
  let touch: { x: number; y: number; vertical: boolean } | undefined;
  let armed: { direction: Direction; until: number } | undefined;
  let pin: { position: MessagePosition; applied: number } | undefined;
  let dragging = false;
  let priorTop = 0;

  function cancel() {
    positionRevision++;
    pin = undefined;
    armed = undefined;
  }

  // A clamped scroll event is a layout result, not a new reading position.
  // Check the actual offset too, in case a user scroll precedes its event.
  function pinned() {
    const container = el.value;
    if (!pin || !container) return;
    const bottom = Math.max(0, container.scrollHeight - container.clientHeight);
    if (Math.abs(container.scrollTop - Math.min(pin.applied, bottom)) <= 1) return pin.position;
    pin = undefined;
  }

  function adjust() {
    const container = el.value;
    if (!container || !pin || !pinned() || locating.value || historical.value) return;
    const target = positionTop(container, pin.position);
    const bottom = Math.max(0, container.scrollHeight - container.clientHeight);
    const top = Math.max(0, Math.min(target, bottom));
    if (Math.abs(top - container.scrollTop) > 0.5) viewport.restore(container, top);
    pin.applied = container.scrollTop;
    priorTop = pin.applied;
  }

  function hold(position: MessagePosition) {
    const container = el.value;
    if (!container) return;
    pin = { position, applied: container.scrollTop };
    store.scrollPositions[branch().id] = position;
  }

  function restore() {
    if (pin || historical.value || locating.value) return;
    const id = branch().id;
    if (store.switchPositions.has(id)) return;
    const saved = store.scrollPositions[id];
    hold(saved && !(saved.bottom && after.value) ? saved : { top: 0, bottom: !after.value });
    adjust();
  }

  // Read the outgoing DOM before Vue patches or removes it. A final native
  // scroll event may still be queued when navigation starts.
  watch(
    [() => branch().id, historical, locating, after],
    ([id, history, jump, gap], [prev, wasHistory, wasJump, hadGap]) => {
      if (id === prev && history === wasHistory && jump === wasJump) {
        if (gap && pin?.position.bottom) cancel();
        return;
      }
      if (!wasHistory && !wasJump && (prev !== id || history)) remember(prev, hadGap);
      reset();
    },
  );
  onBeforeUnmount(() => {
    if (!historical.value && !locating.value) remember(branch().id, after.value);
    reset();
  });

  watch(
    [() => branch().id, () => turns.value[0]?.question_version_id],
    ([id, first], [previousId, previous]) => {
      if (id !== previousId) return;
      const container = el.value;
      if (
        viewport.following() ||
        pin ||
        !previous ||
        !first ||
        !container ||
        historical.value ||
        locating.value ||
        branch().total_turns === undefined
      )
        return;
      const visible = firstVisible(container);
      if (!visible || !turns.value.some((t) => t.question_version_id === visible.question)) {
        cancel();
        return;
      }
      // Vue reuses the keyed old rows. Pin the first visible paragraph, not total
      // scrollHeight, which can change independently at the streaming end.
      hold({ top: container.scrollTop, bottom: false, anchor: visible });
      armed = undefined;
      viewport.pause();
      void nextTick(adjust);
    },
  );

  function remember(id: string, hasAfter: boolean) {
    const container = el.value;
    const detail = store.branchesById[id];
    if (!container || !container.clientHeight || pinned() || !detail) return;
    const top = Math.max(0, container.scrollTop);
    const bottom =
      !hasAfter &&
      (viewport.following() || container.scrollHeight - container.clientHeight - top <= 1);
    const anchor = bottom ? undefined : firstVisible(container);
    store.scrollPositions[id] = { top, bottom, anchor };
    if (bottom) delete store.reading[id];
    else if (
      anchor &&
      detail.total_turns !== undefined &&
      detail.turns.some((t) => t.question_version_id === anchor.question)
    )
      store.reading[id] = anchor.question;
  }

  async function load(direction: Direction, retry = false) {
    if (loading.value || (failed.value[direction] && !retry) || locating.value || historical.value)
      return;
    if (direction === 'before' ? !before.value : !after.value) return;
    const boundary = direction === 'before' ? turns.value[0] : turns.value.at(-1);
    if (!boundary) return;
    const visit = generation;
    armed = undefined;
    viewport.pause();
    delete failed.value[direction];
    loading.value = { direction, started: performance.now() };
    try {
      const id = branch().id;
      if (direction === 'before' && !localBefore.value) {
        await store.loadSwitchHistory(id);
        return;
      }
      await recoverRead(
        () => store.loadPage(id, direction, boundary.question_version_id),
        () => visit === generation && branch().id === id,
      );
    } catch (error) {
      if (visit === generation && !(error instanceof DOMException && error.name === 'AbortError'))
        failed.value[direction] = true;
    } finally {
      if (visit === generation) loading.value = undefined;
    }
  }

  watch(
    [() => branch().id, () => inherited.value?.items[0]?.question_version_id],
    ([id], [previousId]) => {
      if (id !== previousId) return;
      const container = el.value;
      if (
        !container ||
        pin ||
        viewport.following() ||
        historical.value ||
        locating.value ||
        !inherited.value
      )
        return;
      const anchor = firstVisible(container);
      if (!anchor) return;
      hold({ top: container.scrollTop, bottom: false, anchor });
      armed = undefined;
      void nextTick(adjust);
    },
  );

  watch(
    () => store.switchCreated,
    (result) => {
      const container = el.value;
      if (
        !result ||
        result.parent !== branch().id ||
        viewport.following() ||
        !container ||
        historical.value ||
        (!after.value && container.scrollHeight - container.scrollTop - container.clientHeight <= 1)
      )
        return;
      const anchor = firstVisible(container);
      if (anchor) store.switchPositions.set(result.branchId, anchor);
    },
    { flush: 'sync' },
  );

  watch(
    [() => branch().id, localBefore, historical],
    async ([id, earlier, old]) => {
      if (old || earlier || !inherited.value) return;
      const visit = generation;
      const revision = positionRevision;
      await nextTick();
      const container = el.value;
      if (!container || visit !== generation || !inherited.value || locating.value) return;
      const anchor = store.switchPositions.get(id);
      if (anchor) {
        store.switchPositions.delete(id);
        if (revision !== positionRevision) return;
        if (!inherited.value.items.some((t) => t.question_version_id === anchor.question)) {
          try {
            await store.loadSwitchHistory(id, 'at', anchor.question);
            await nextTick();
          } catch {
            if (visit === generation) failed.value.before = true;
            return;
          }
        }
        if (visit !== generation || revision !== positionRevision) return;
        viewport.pause();
        hold({ top: container.scrollTop, bottom: false, anchor });
        adjust();
      } else if (
        !viewport.following() &&
        inherited.value.before &&
        container.scrollHeight <= container.clientHeight
      ) {
        await load('before');
      }
    },
    { immediate: true },
  );

  function near(direction: Direction) {
    const container = el.value;
    if (!container) return;
    const distance =
      direction === 'before'
        ? container.scrollTop
        : container.scrollHeight - container.clientHeight - container.scrollTop;
    if (distance <= 240) void load(direction);
  }

  function intent(delta: number) {
    if (!delta) return;
    viewport.finishReveal();
    cancel();
    const container = el.value;
    if (
      delta < 0 &&
      viewport.following() &&
      container &&
      container.scrollHeight > container.clientHeight
    )
      viewport.pause();
    const direction = delta < 0 ? 'before' : 'after';
    if (direction === 'before' ? !before.value : !after.value) return;
    armed = { direction, until: performance.now() + 600 };
    near(direction);
  }

  function insideIndependentScroller(event: Event) {
    const nested = (event.target as Element)?.closest?.('.overscroll-contain');
    return nested && nested !== el.value && nested.scrollHeight > nested.clientHeight;
  }

  function key(event: KeyboardEvent) {
    if (
      event.defaultPrevented ||
      event.ctrlKey ||
      event.metaKey ||
      event.altKey ||
      insideIndependentScroller(event) ||
      (event.target as Element)?.closest?.('input, textarea, button, [contenteditable=true]')
    )
      return;
    if (['PageUp', 'ArrowUp', 'Home'].includes(event.key)) intent(-1);
    else if (['PageDown', 'ArrowDown', 'End'].includes(event.key)) intent(1);
    else if (event.key === ' ') intent(event.shiftKey ? -1 : 1);
  }

  function scroll() {
    const top = el.value?.scrollTop ?? 0;
    const delta = top - priorTop;
    priorTop = top;
    if (dragging && delta) intent(delta);
    if (!historical.value && !locating.value) remember(branch().id, after.value);
    if (viewport.following()) return;
    if (armed && performance.now() <= armed.until) near(armed.direction);
  }

  function reset() {
    generation++;
    dragging = false;
    touch = undefined;
    cancel();
    loading.value = undefined;
    failed.value = {};
  }
  const pending = computed(() =>
    phase.value !== 'immediate' ? loading.value?.direction : undefined,
  );

  return {
    turns,
    localBefore,
    inherited,
    before,
    after,
    adjust,
    pinned,
    restore,
    scroll,
    cancel,
    pending,
    failed,
    load,
    events: {
      // 用户停下后才固定阅读段落。惯性期间不校正，下一次手势或实际位移立即解除。
      scrollend: () => {
        viewport.finishReveal();
        const container = el.value;
        if (
          !container ||
          pin ||
          viewport.following() ||
          historical.value ||
          locating.value ||
          dragging
        )
          return;
        const position = store.scrollPositions[branch().id];
        if (position && !position.bottom && Math.abs(position.top - container.scrollTop) <= 1)
          hold({ top: container.scrollTop, bottom: false, anchor: firstVisible(container) });
      },
      wheel: (e: WheelEvent) => {
        if (!e.ctrlKey && !e.defaultPrevented && !insideIndependentScroller(e)) intent(e.deltaY);
      },
      keydown: key,
      touchstart: (e: TouchEvent) => {
        const point = e.touches[0];
        touch =
          e.touches.length === 1 && !insideIndependentScroller(e)
            ? { x: point.clientX, y: point.clientY, vertical: false }
            : undefined;
      },
      touchmove: (e: TouchEvent) => {
        if (!touch) return;
        if (e.defaultPrevented || e.touches.length !== 1) {
          touch = undefined;
          return;
        }
        const point = e.touches[0];
        const delta = touch.y - point.clientY;
        if (!touch.vertical) {
          const axis = touchAxis(point.clientX - touch.x, delta);
          if (!axis) return;
          if (axis === 'horizontal') {
            touch = undefined;
            return;
          }
          touch.vertical = true;
        }
        intent(delta);
        touch.y = point.clientY;
      },
      pointerdown: (e: PointerEvent) => {
        if (e.pointerType !== 'touch') cancel();
        dragging = e.pointerType === 'mouse' && e.target === el.value;
        if (dragging) viewport.finishReveal();
      },
      pointerup: () => {
        dragging = false;
      },
      pointercancel: () => {
        dragging = false;
      },
    },
  };
}
