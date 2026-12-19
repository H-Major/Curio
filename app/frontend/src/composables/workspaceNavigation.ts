import {
  computed,
  inject,
  onBeforeUnmount,
  provide,
  shallowRef,
  watch,
  type InjectionKey,
  type Ref,
} from 'vue';
import { useBranchStore, useProjectStore, useTreeStore } from '@/stores';
import type { Router, RouteLocationNormalized, RouteLocationRaw } from 'vue-router';

export interface Destination {
  path: string;
  branchId: string;
  projectId: string;
  draft: string;
  title: string;
  started: number;
}

export interface WorkspaceNavigation {
  opening: Readonly<Ref<Destination | undefined>>;
  blocked: Readonly<Ref<boolean>>;
  error: Readonly<Ref<string>>;
  retry: () => void;
  cancel: () => void;
  go: (target: RouteLocationRaw) => Promise<void>;
}

export const navigationKey: InjectionKey<WorkspaceNavigation> = Symbol('navigation');
export function useNavigation() {
  return inject(navigationKey, null);
}

export function provideNavigation(
  router: Router,
  confirmed: Ref<RouteLocationNormalized | undefined>,
  error: Ref<string>,
  retry: () => void,
) {
  const trees = useTreeStore();
  const projects = useProjectStore();
  const branches = useBranchStore();
  const opening = shallowRef<Destination>();
  let redirect: { path: string; started: number } | undefined;

  function begin(to: RouteLocationNormalized, started = performance.now()) {
    const branchId = String(to.params.branchId ?? '');
    const projectId = String(to.params.projectId ?? '');
    const draft = String(to.query.draft ?? '');
    const title = draft
      ? '新建分支'
      : branchId
        ? trees.getBranchById(branchId)?.title
        : (projects.projects.find((p) => p.id === projectId)?.title ?? '项目');
    opening.value = {
      path: to.fullPath,
      branchId,
      projectId,
      draft,
      title: title || '会话',
      started,
    };
    error.value = '';
    branches.clearActiveSelection();
  }

  const blocked = computed(() =>
    Boolean(opening.value && opening.value.path !== confirmed.value?.fullPath),
  );
  watch(
    () => {
      const target = opening.value;
      if (!target || blocked.value || error.value || confirmed.value !== router.currentRoute.value)
        return;
      const id = target.branchId;
      if (!id || target.draft || branches.branchesById[id] || branches.loadErrors[id])
        return target;
    },
    (ready) => {
      if (ready && opening.value === ready) opening.value = undefined;
    },
    { flush: 'post' },
  );

  const removeBefore = router.beforeEach((to, from) => {
    if (from.fullPath === to.fullPath) return;
    begin(to, redirect?.path === to.fullPath ? redirect.started : undefined);
    redirect = undefined;
  });
  const removeAfter = router.afterEach((to, _, failure) => {
    if (
      failure &&
      opening.value?.path === to.fullPath &&
      router.currentRoute.value.fullPath !== to.fullPath
    ) {
      opening.value = undefined;
    }
  });
  const removeError = router.onError((e, to) => {
    if (opening.value?.path === to.fullPath) error.value = e.message;
  });
  onBeforeUnmount(() => {
    removeBefore();
    removeAfter();
    removeError();
  });

  async function go(target: RouteLocationRaw) {
    if (blocked.value) {
      if (
        router.resolve(target).fullPath === confirmed.value?.fullPath &&
        router.options.history.state.back === confirmed.value.fullPath
      ) {
        router.back();
        return;
      }
      await router.replace(target);
    } else await router.push(target);
  }
  function cancel() {
    if (confirmed.value) void go(confirmed.value.fullPath);
  }
  function replace(target: RouteLocationRaw) {
    const started = opening.value?.started;
    if (started !== undefined) redirect = { path: router.resolve(target).fullPath, started };
    return router.replace(target);
  }
  const navigation = { opening, blocked, error, retry, cancel, go };
  provide(navigationKey, navigation);
  return { ...navigation, begin, replace };
}
