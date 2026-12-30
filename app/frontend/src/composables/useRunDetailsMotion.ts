import { inject, nextTick, onBeforeUnmount, ref, watch, type InjectionKey } from 'vue';

// 外层消息流直接跟随详情的高度动画，避免再叠加一段有延迟的滚动。
export const runDetailsMotionKey: InjectionKey<(motion: Animation) => void> = Symbol();

export function useRunDetailsMotion(view: () => string) {
  const body = ref<HTMLElement>();
  const notify = inject(runDetailsMotionKey, null);
  let motion: Animation | undefined;

  watch(view, async (_, __, cleanup) => {
    const el = body.value;
    if (!el?.animate || !window.matchMedia?.('(prefers-reduced-motion: no-preference)').matches)
      return;

    // 切换时预览会被替换。更新前量当前可见高度，快速反向点击也从中途接续。
    const from = el.getBoundingClientRect().height;
    // 收起时先固定外层高度，避免测量新布局时浏览器提前把消息流裁到新底部。
    el.style.height = `${from}px`;
    motion?.cancel();
    let current = true;
    cleanup(() => {
      current = false;
      el.style.height = '';
    });
    await nextTick();
    if (!current || body.value !== el) return;
    const to = el.firstElementChild?.getBoundingClientRect().height ?? 0;
    el.style.height = '';
    if (Math.abs(to - from) < 1) return;
    motion = el.animate(
      [{ height: `${from}px` }, { height: `${to}px` }],
      { duration: 220, easing: 'cubic-bezier(0.2, 0, 0, 1)' },
    );
    notify?.(motion);
  });
  onBeforeUnmount(() => motion?.cancel());
  return body;
}
