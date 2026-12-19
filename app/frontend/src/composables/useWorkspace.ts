import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { useRouter, type RouteLocationNormalizedLoaded } from 'vue-router';
import {
  useBranchStore,
  useTreeStore,
  useRunStore,
  useProjectStore,
  useSettingsStore,
  useUsageStore,
} from '@/stores';
import { adjacent } from '@/engine/catalog';
import { pushToast } from '@/lib/toast';
import { useSettingsNavigation } from './useSettingsNavigation';
import type { ChildSession } from './useChildDrafts';

export function useWorkspace(closePanorama: () => void) {
  const router = useRouter(),
    projects = useProjectStore(),
    trees = useTreeStore(),
    branches = useBranchStore();
  const runs = useRunStore(),
    usage = useUsageStore(),
    settings = useSettingsStore();
  const settingsPage = useSettingsNavigation(router);
  let pendingArchive = false;
  const confirmed = shallowRef<RouteLocationNormalizedLoaded>();
  // 草稿完成时先从编辑队列释放。保留当前面板，直到目标路由确认，避免中途闪回父节点。
  const confirmedChild = shallowRef<ChildSession | null>(null);
  const failure = ref('');
  let syncedInvalidation = -1;
  let generation = 0,
    ready = false,
    disposed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const branchPath = (treeId: string, branchId: string) => ({
    name: 'branch',
    params: { treeId, branchId },
  });
  function childPath(treeId: string, branchId: string, draftId?: string) {
    return { ...branchPath(treeId, branchId), query: draftId ? { draft: draftId } : {} };
  }

  // Only the confirmed page may change its own position or follow a completed request.
  watch(
    () => branches.childSession?.draftId,
    (id) => {
      const route = confirmed.value;
      if (
        !id ||
        !route ||
        router.currentRoute.value !== route ||
        route.query.draft !== branches.childSession?.key ||
        route.query.draft === id
      )
        return;
      void router.replace(
        childPath(String(route.params.treeId), String(route.params.branchId), id),
      );
    },
  );
  watch(
    () => branches.childCreated,
    (result) => {
      if (!result || router.currentRoute.value !== confirmed.value || !confirmed.value?.query.draft)
        return;
      void router.replace(branchPath(result.treeId, result.branchId));
    },
  );

  function forget(id: string) {
    const ids = trees.treeDetailsById[id]?.branches.map((n) => n.id) ?? [];
    runs.markBranchesDeleted(ids);
    branches.removeDeletedBranches(ids);
    usage.removeBranchContext(ids);
    trees.evict(id);
  }
  async function sync(navigating = false) {
    const seq = ++generation;
    const route = router.currentRoute.value;
    const stale = () =>
      disposed || seq !== generation || router.currentRoute.value.fullPath !== route.fullPath;
    const tid = String(route.params.treeId ?? ''),
      bid = String(route.params.branchId ?? '');
    const oldPid = projects.currentId,
      oldProjects = projects.projects.map((p) => p.id),
      oldTrees = trees.trees.map((t) => t.id);
    const intent = navigating || confirmed.value?.fullPath !== route.fullPath;
    const previous = branches.currentBranchId;
    try {
      if (intent && previous && previous !== bid)
        void branches.flushQuestionDraftSync(previous).catch(() => {});
      // A confirmed, up-to-date topology already proves membership on a local jump.
      // External links, reconnects and WS invalidations must still resolve against the server.
      const cached = trees.treeDetailsById[tid];
      const local =
        intent &&
        confirmed.value?.params.treeId === tid &&
        syncedInvalidation === projects.invalidation &&
        runs.wsState === 'connected' &&
        cached?.project_id === oldPid &&
        cached.catalog_revision === projects.revision &&
        cached.branches.some((n) => n.id === bid);
      const invalidation = projects.invalidation;
      if (!local) await projects.refresh();
      if (stale()) return;
      if (projects.archiveOpen) void projects.refreshArchive();
      const available = projects.projects.map((p) => p.id);
      let pid = String(route.params.projectId ?? '');
      let detail = tid ? trees.treeDetailsById[tid] : undefined;
      let hidden = false;
      if (tid) {
        try {
          if (
            !detail ||
            detail.catalog_revision < projects.revision ||
            detail.project_id !== oldPid ||
            !intent
          )
            detail = await trees.loadTree(tid);
          pid = detail.project_id;
        } catch (e) {
          if (stale()) return;
          const code = (e as { code?: string }).code;
          if (!['PROJECT_ARCHIVED', 'PENDING_DELETE', 'NOT_FOUND'].includes(code ?? '')) throw e;
          hidden = true;
          if (intent) {
            pushToast(e instanceof Error ? e.message : '链接已失效', { variant: 'warning' });
            if (code === 'PROJECT_ARCHIVED') pendingArchive = true;
          }
          detail = undefined;
          pid = oldPid;
        }
      }
      if (stale()) return;
      if (!available.includes(pid)) {
        if (route.params.projectId && intent) {
          await projects.refreshArchive();
          if (stale()) return;
          if (projects.archived.some((p) => p.id === pid)) pendingArchive = true;
          pushToast('项目已归档或删除，已返回可用项目', { variant: 'warning' });
        }
        const recent = projects.last();
        pid = oldPid
          ? adjacent(oldProjects, oldPid, available)
          : recent && available.includes(recent)
            ? recent
            : available[0];
      }
      const rows = local ? trees.trees : await projects.list(pid);
      if (stale()) return;
      // Recheck membership if a move raced the two snapshots.
      if (detail && !rows.some((t) => t.id === tid)) {
        projects.invalidate();
        return;
      }
      const members = new Set(rows.map((t) => t.id));
      for (const cached of Object.values(trees.treeDetailsById)) {
        if (
          !available.includes(cached.project_id) ||
          (cached.project_id === pid && !members.has(cached.id))
        ) {
          if ((cached.id === tid && hidden) || !available.includes(cached.project_id))
            forget(cached.id);
          else
            void trees.loadTree(cached.id).catch((e) => {
              if (['PROJECT_ARCHIVED', 'NOT_FOUND', 'PENDING_DELETE'].includes(e.code))
                forget(cached.id);
            });
        }
      }
      if (hidden || (trees.currentTreeId && trees.currentTreeId !== tid)) closePanorama();
      for (const row of rows) {
        if (
          row.id !== tid &&
          trees.isExpanded(row.root_branch_id) &&
          (!confirmed.value || oldPid !== pid)
        )
          void branches.loadChildIndex(row.id);
        const cached = trees.treeDetailsById[row.id];
        if (
          row.id !== tid &&
          ((row.branch_count > 1 && trees.isExpanded(row.root_branch_id)) || cached) &&
          (!cached || row.revision > cached.revision)
        ) {
          void trees
            .loadTree(row.id)
            .then((d) => {
              for (const n of d.branches) delete runs.knownDeletedBranchIds[n.id];
            })
            .catch(() => {});
        }
      }
      if (!detail && rows.length) {
        const recent = projects.recent(pid);
        const next =
          hidden && pid === oldPid ? adjacent(oldTrees, tid, [...members]) : recent?.treeId;
        const row = rows.find((t) => t.id === next) ?? rows[0];
        const remembered =
          recent &&
          row.id === recent.treeId &&
          typeof recent.branchId === 'string' &&
          !(hidden && pid === oldPid);
        await router.replace(
          childPath(
            row.id,
            remembered ? recent.branchId : row.root_branch_id,
            remembered && typeof recent.draftId === 'string' ? recent.draftId : undefined,
          ),
        );
        return;
      }
      if (detail) {
        const node = detail.branches.find((n) => n.id === bid);
        if (!node) {
          pushToast('该节点不属于这棵树或已被删除', { variant: 'warning' });
          await router.replace(branchPath(tid, detail.root_branch_id));
          return;
        }
        for (const n of detail.branches) delete runs.knownDeletedBranchIds[n.id];
        const token = typeof route.query.draft === 'string' ? route.query.draft : '';
        const child = intent && token ? await branches.resolveChild(bid, token) : null;
        if (stale()) return;
        if (intent && token && !child) {
          void branches.loadChildIndex(tid);
          await router.replace(branchPath(tid, bid));
          return;
        }
        if (intent) branches.activateChild(child);
        if (intent || oldPid !== pid)
          projects.remember(pid, {
            treeId: tid,
            branchId: bid,
            draftId: branches.childSession?.draftId ?? undefined,
          });
        trees.activate(tid);
        if (!local || confirmed.value?.params.treeId !== tid) void branches.loadChildIndex(tid);
        if (intent) {
          trees.expandAncestors(bid);
          if (child && !trees.isExpanded(bid)) trees.toggleExpand(bid);
          void nextTick(() =>
            document
              .getElementById(child ? 'draft-row-' + child.key : 'branch-row-' + bid)
              ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' }),
          );
        }
      } else {
        if (route.params.projectId !== pid) {
          await router.replace({ name: 'project', params: { projectId: pid } });
          return;
        }
        if (intent || oldPid !== pid) projects.remember(pid);
        branches.activateChild(null);
        trees.activate(null);
        branches.currentBranchId = null;
        branches.setSecondaryBranch(null);
        branches.syncActiveSubscriptions();
      }
      syncedInvalidation = invalidation;
      if (intent) confirmedChild.value = branches.childSession;
      confirmed.value = router.currentRoute.value;
      failure.value = '';
      if (pendingArchive) {
        pendingArchive = false;
        void settingsPage.open('archive');
      }
    } catch (e) {
      if (stale()) return;
      const message = e instanceof Error ? e.message : '加载项目失败';
      if (confirmed.value && route !== confirmed.value && route.query.draft) {
        pushToast(message, { variant: 'warning' });
        await router.replace(confirmed.value.fullPath);
        return;
      }
      failure.value = message;
    }
  }
  function schedule() {
    if (!ready) return;
    clearTimeout(timer);
    timer = setTimeout(() => void sync(), 35);
  }
  function visible() {
    if (document.visibilityState === 'visible') schedule();
  }
  watch(() => projects.invalidation, schedule);
  watch(router.currentRoute, (to, from) => {
    if (settingsPage.handleRoute(to, from)) {
      if (confirmed.value?.fullPath === to.fullPath) confirmed.value = to;
      return;
    }
    if (ready) void sync(true);
  });
  async function start() {
    try {
      settings.applyLocalPrefsToDom();
      runs.setBranchRefreshHook((id, request) => branches.refreshBranchIfLoaded(id, request));
      await Promise.all([settings.init(), router.isReady()]);
      if (disposed) return;
      ready = true;
      runs.initWs();
      await sync(true);
    } catch (e) {
      failure.value = e instanceof Error ? e.message : '初始化失败';
    }
  }
  onMounted(() => {
    document.addEventListener('visibilitychange', visible);
    void start();
  });
  onBeforeUnmount(() => {
    disposed = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', visible);
    projects.dispose();
    runs.disposeWs();
  });
  return {
    confirmed,
    confirmedChild,
    settingsPage,
    failure,
    retry: () => (ready ? sync(true) : start()),
  };
}
