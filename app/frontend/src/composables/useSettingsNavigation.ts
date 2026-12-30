import { ref, type InjectionKey, type Ref } from 'vue';
import type { Router, RouteLocationNormalizedLoaded } from 'vue-router';
import { generateUuid } from '@/lib/utils';
import type { ConnectionTarget } from './useConnectionSettings';

export const settingsVisibleKey: InjectionKey<Readonly<Ref<boolean>>> = Symbol('settingsVisible');

export type SettingsTarget = ConnectionTarget | 'account' | 'demo' | { page: 'public' };
type Target = SettingsTarget | 'archive';

// 一次打开只占一个同地址的历史项。分类、凭据和未提交的表单不进入历史。
export function useSettingsNavigation(router: Router) {
  const history = router.options.history;
  const visible = ref(false);
  const target = ref<Target>();
  let marker = '';
  let origin = '';
  let entering = false;
  let leaving = false;
  const owned = () => !!marker && history.state.curioSettings === marker;

  // 刷新后 history.state 可能还在。只接受本页主动创建的记录。
  if (history.state.curioSettings) {
    history.replace(history.location, { ...history.state, curioSettings: null });
  }

  async function open(destination?: Target) {
    if (leaving) return;
    target.value = destination;
    if (entering || visible.value) return;
    entering = true;
    const route = router.currentRoute.value;
    origin = route.fullPath;
    marker = generateUuid();
    try {
      await router.push({
        path: route.path,
        query: route.query,
        hash: route.hash,
        force: true,
        state: { curioSettings: marker },
      });
    } finally {
      entering = false;
    }
  }

  function close() {
    if (leaving || !visible.value) return;
    if (owned()) {
      leaving = true;
      router.back();
    } else {
      visible.value = false;
      target.value = undefined;
    }
  }

  // 只消费设置进出。设置打开时发生的真实路由校正仍交给工作区处理。
  function handleRoute(to: RouteLocationNormalizedLoaded, from: RouteLocationNormalizedLoaded) {
    const wasOpen = visible.value;
    visible.value = owned();
    leaving = false;
    if (!visible.value) target.value = undefined;
    if (wasOpen === visible.value) return false;
    if (wasOpen && to.fullPath === origin && from.fullPath !== origin) {
      // 进入设置期间，临时草稿可能已获得正式 ID 或转为新分支。
      origin = from.fullPath;
      void router.replace(origin);
      return true;
    }
    return from.fullPath === to.fullPath;
  }

  return { visible, target, open, close, handleRoute };
}
