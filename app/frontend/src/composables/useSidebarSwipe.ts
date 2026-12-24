import { onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue';
import { touchAxis } from '@/lib/touchAxis';
import { clamp } from '@/lib/utils';

const edgeInset = 24;
const travelFraction = 0.35;
const flickSpeed = 0.5; // CSS px / ms
const flickDistance = 28;

const controls = [
  'input',
  'textarea',
  'select',
  'a',
  'label',
  '[contenteditable]',
  '[role="separator"]',
  '[role="slider"]',
  '[data-no-sidebar-swipe]',
  '.composer-surface',
  'main aside',
  '[inert]',
].join(',');
const overlay = [
  ':is([role="dialog"], [aria-modal="true"]):not([data-sidebar-drawer])',
  '[role="menu"]',
  '[role="listbox"]',
  '[role="toolbar"]',
  '.curio-panorama-grid',
].join(',');

export function sidebarBlocked(owner?: HTMLElement) {
  // 设置和右侧栏本身是模态层，其上的确认框、菜单等仍应阻止侧滑。
  if (owner) return [...document.querySelectorAll(overlay)].some((el) => el !== owner);
  return !!document.querySelector(overlay);
}

// 按实际可滚范围判断。表格、代码和深层目录滚到底时也不移交这次手势。
function canStart(target: EventTarget | null, root: EventTarget | null): target is Element {
  if (!(target instanceof Element) || target.closest(controls)) return false;
  for (let el: Element | null = target; el && el !== root; el = el.parentElement) {
    if (el.scrollWidth > el.clientWidth && /auto|scroll/.test(getComputedStyle(el).overflowX))
      return false;
  }
  return true;
}

export function useSidebarSwipe(
  enabled: () => boolean,
  open: () => boolean,
  width: () => number,
  commit: (open: boolean) => void,
  owner?: Readonly<Ref<HTMLElement | undefined>>,
  side: 'left' | 'right' = 'left',
) {
  const progress = ref<number | null>(null);
  let active: AbortController | undefined;
  let composing: Element | null = null;

  function cancel() {
    active?.abort();
    active = undefined;
    progress.value = null;
  }
  watch([enabled, open], cancel, { flush: 'sync' });

  function composition(event: CompositionEvent) {
    composing = event.type === 'compositionstart' ? (event.target as Element) : null;
    cancel();
  }

  function blocked() {
    return (
      composing?.isConnected ||
      window.getSelection()?.isCollapsed === false ||
      sidebarBlocked(owner?.value)
    );
  }

  // 菜单的 document 捕获监听可能在 touchstart 前就将其关闭。
  // 记住按下时的上层，避免同一次触摸继续滑动底下的抽屉。
  let blockedPress = false;
  function recordPress(event: PointerEvent) {
    blockedPress = event.pointerType === 'touch' && enabled() && blocked();
  }
  onMounted(() => window.addEventListener('pointerdown', recordPress, true));
  onBeforeUnmount(() => {
    window.removeEventListener('pointerdown', recordPress, true);
    cancel();
  });

  function start(event: TouchEvent, allowButtons = false) {
    if (event.touches.length !== 1 || !enabled() || event.defaultPrevented || blockedPress) return;
    const origin = event.touches[0];
    // 两侧留给系统返回和浏览器前进。
    if (origin.clientX < edgeInset || origin.clientX > window.innerWidth - edgeInset) return;
    const target = event.target;
    if (!canStart(target, event.currentTarget) || blocked()) return;

    const closing = open();
    // 抽屉和设置菜单的导航项整行都是按钮，正文中的按钮仍保留原交互。
    if (!closing && !allowButtons && target.closest('button, [role="button"]')) return;
    // 预留横滑的区域中，浏览器可能派发不可取消的首次移动。
    const reserved =
      closing ||
      target.hasAttribute('data-sidebar-swipe') ||
      (event.currentTarget instanceof Element &&
        event.currentTarget.hasAttribute('data-sidebar-swipe'));
    cancel();
    const size = width();
    // 沿本次开合方向为正，折返为负。
    const sign = (closing ? -1 : 1) * (side === 'right' ? -1 : 1);
    const samples = [{ x: 0, time: event.timeStamp }];
    active = new AbortController();
    const options = { signal: active.signal, capture: true };
    const distance = (point: Touch) => sign * (point.clientX - origin.clientX);

    function move(e: TouchEvent) {
      const point = e.touches[0];
      if (e.touches.length !== 1 || point.identifier !== origin.identifier) return cancel();
      const x = distance(point);
      if (progress.value === null) {
        const axis = touchAxis(x, point.clientY - origin.clientY);
        if (!axis) return;
        if (axis !== 'horizontal' || x < 0 || (!e.cancelable && !reserved) || blocked())
          return cancel();
      }
      if (e.cancelable) e.preventDefault();
      // 折返时从转向点重新测速，停住后不沿用之前的甩动速度。
      const last = samples[samples.length - 1];
      if ((x - last.x) * (last.x - samples[0].x) < 0) samples.splice(0, samples.length - 1);
      while (samples.length && e.timeStamp - samples[0].time > 100) samples.shift();
      samples.push({ x, time: e.timeStamp });
      const travel = clamp(x / size, 0, 1);
      progress.value = closing ? 1 - travel : travel;
    }

    function end(e: TouchEvent) {
      const point = e.changedTouches[0];
      if (progress.value === null || point?.identifier !== origin.identifier) return cancel();
      if (e.cancelable) e.preventDefault();
      const x = distance(point);
      const first = samples.find((s) => e.timeStamp - s.time <= 100);
      const speed = first ? (x - first.x) / Math.max(1, e.timeStamp - first.time) : 0;
      const complete =
        speed > -flickSpeed &&
        (x >= size * travelFraction || (x >= flickDistance && speed >= flickSpeed));
      cancel();
      if (complete && !blocked()) commit(!closing);
    }

    // 只在本次单指操作期间监听，纵向滚动一经确认就解除监听。
    window.addEventListener('touchstart', cancel, options);
    // 流式渲染会替换正文节点。后续触摸仍发给原节点，此时事件不再经过 window。
    target.addEventListener('touchmove', move as EventListener, { ...options, passive: false });
    target.addEventListener('touchend', end as EventListener, { ...options, passive: false });
    target.addEventListener('touchcancel', cancel, options);
    window.addEventListener('blur', cancel, options);
    document.addEventListener('visibilitychange', cancel, options);
  }

  return { progress, start, composition, cancel };
}
