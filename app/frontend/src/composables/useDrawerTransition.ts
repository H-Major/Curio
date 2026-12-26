import { nextTick, ref, watch, type Ref } from 'vue';

export function useDrawerTransition(
  visible: () => boolean,
  mountedDrawer: Ref<boolean>,
) {
  const drawerPanel = ref<HTMLElement>();
  const leavingForNavigation = ref(false);

  // 拖动和回弹期间保留同一份列表。过渡中重新打开时，旧回调不得卸载新抽屉。
  watch(
    visible,
    async (show, _, cleanup) => {
      if (show) {
        leavingForNavigation.value = false;
        mountedDrawer.value = true;
        return;
      }
      let current = true;
      cleanup(() => {
        current = false;
      });
      await nextTick();
      if (!current) return;
      const panel = drawerPanel.value;
      const animations = panel?.getAnimations?.() ?? [];
      // 部分浏览器在样式更新后还拿不到过渡对象，避免导航时提前卸载抽屉。
      if (
        !animations.length &&
        leavingForNavigation.value &&
        panel &&
        window.matchMedia?.('(prefers-reduced-motion: no-preference)').matches
      ) {
        const seconds = parseFloat(getComputedStyle(panel).transitionDuration);
        const timer = window.setTimeout(() => {
          mountedDrawer.value = false;
        }, seconds * 1000);
        cleanup(() => window.clearTimeout(timer));
        return;
      }
      await Promise.allSettled(animations.map((animation) => animation.finished));
      if (current) mountedDrawer.value = false;
    },
  );

  return { drawerPanel, leavingForNavigation };
}
