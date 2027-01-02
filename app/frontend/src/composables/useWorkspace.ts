import { machineActive, endpointFor } from '@/remote/scope';
import { getActivePinia } from 'pinia';
import { useCommandRecovery } from '@/lib/commandRecovery';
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
import { interruptedRead, readRecovery } from '@/lib/readRecovery';
import { measureRemote } from '@/lib/remoteTiming';
import { provideNavigation } from './workspaceNavigation';
import { adjacent, CHATS } from '@/engine/catalog';
import { accessDenied, libraryChanged } from '@/lib/workspaceAccess';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { useAuthStore } from '@/stores/auth';
import { clearToasts, pushToast } from '@/lib/toast';
import { useSettingsNavigation } from './useSettingsNavigation';
import type { ChildSession } from './useChildDrafts';
import { getWsClient, type WorkspaceReads } from '@/api/transport';
import { useQuietRunRecovery } from './useQuietRunRecovery';

export function useWorkspace(closePanorama: () => void, takeReads?: () => WorkspaceReads | undefined) {
  const pinia=getActivePinia();
  const {wakeCommandReads} = useCommandRecovery(pinia);
  const auth = useAuthStore(pinia);
  const activeMachine=machineActive(pinia);
  const endpoint=endpointFor(pinia);
  const device = useDevicePreferences(pinia);
  const router = useRouter(),
    projects = useProjectStore(pinia),
    trees = useTreeStore(pinia),
    branches = useBranchStore(pinia);
  watch(
    router.currentRoute,
    () => {
      branches.switchVisit++;
    },
    { flush: 'sync' },
  );
  watch(
    () => branches.switchCreated,
    (result) => {
      if (!result || result.visit !== branches.switchVisit) return;
      const route = router.currentRoute.value;
      const fromPrimary = !route.query.draft && route.params.branchId === result.parent;
      if (
        route.params.treeId !== result.treeId ||
        (!fromPrimary && branches.secondaryBranchId !== result.parent)
      )
        return;
      void router.push(branchPath(result.treeId, result.branchId));
    },
  );
  const runs = useRunStore(pinia),
    usage = useUsageStore(pinia),
    settings = useSettingsStore(pinia);
  const settingsPage = useSettingsNavigation(router);
  let pendingArchive = false;
  const confirmed = shallowRef<RouteLocationNormalizedLoaded>();
  // 草稿完成时先从编辑队列释放。保留当前面板，直到目标路由确认，避免中途闪回父节点。
  const confirmedChild = shallowRef<ChildSession | null>(null);
  const failure = ref('');
  const navigation = provideNavigation(router, confirmed, failure, retry);
  const syncError = ref('');
  const revoked = ref(false);
  const recovering = ref(false);
  let running = 0;
  let recoveryId = 0;
  let replay = false;
  let inconsistentReads = 0;
  let foreground = false;
  let checked: { path: string; invalidation: number } | undefined;
  let startup = 0;
  const entryPath = router.currentRoute.value.fullPath;
  const reloading =
    (performance.getEntriesByType?.('navigation')[0] as PerformanceNavigationTiming | undefined)
      ?.type === 'reload';
  let homeTarget = '';
  // A visible sidebar can receive a deletion before the navigation refresh runs.
  let confirmedProjects: string[] = [];
  let confirmedRoots: string[] = [];
  function openHome(pid: string) {
    homeTarget = pid;
    if (router.currentRoute.value.name === 'home') void sync(true, projects.isCurrent('active'));
    else void navigation.go({ name: 'home' });
  }
  const canRead = () =>
    activeMachine.value && (endpoint?.available.value ?? true) && !auth.masked && device.live();
  useQuietRunRecovery(canRead);
  watch(
    [() => canRead() && !!projects.libraryId, () => projects.voiceHint?.downloading],
    ([active, downloading]) => {
      // A download started after the directory loaded may have paused polling while masked.
      if (active && (downloading || settings.speechState === 'downloading'))
        void settings.updateSpeechModel();
    },
    { immediate: true },
  );
  const settingsError = ref('');
  let settingsGeneration = 0;
  const settingsRecovery = readRecovery(loadSettings);
  function loadSettings(initial?: WorkspaceReads) {
    if (disposed || revoked.value || !canRead() || settings.isInitialized) return;
    const id = ++settingsGeneration;
    const started = initial?.started ?? performance.now();
    const current = () => id === settingsGeneration && canRead() && !disposed && !revoked.value;
    settingsError.value = '';
    void settings.init(current, initial).then(
      () => {
        if (current()) {
          settingsRecovery.reset();
          measureRemote('settings', started);
        }
      },
      (error) => {
        if (!current()) return;
        if (interruptedRead(error)) settingsRecovery.schedule();
        else settingsError.value = '未能加载提问设置';
      },
    );
  }
  const recovery = readRecovery(() => {
    if (disposed || revoked.value || !canRead()) return;
    if (!ready) void start();
    else if (!running) void sync(true);
  });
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
  async function sync(navigating = false, directoryReady = false) {
    if (!canRead()) {
      foreground = true;
      return;
    }
    if (navigating) inconsistentReads = 0;
    const seq = ++generation;
    running = seq;
    const route = router.currentRoute.value;
    const home = route.name === 'home';
    const external = !confirmed.value && entryPath === route.fullPath && !home;
    const unavailable = async () => {
      pushToast('页面不存在或已不可用，已回到首页', { variant: 'warning' });
      await navigation.replace({ name: 'home' });
    };
    const stale = () =>
      disposed ||
      seq !== generation ||
      router.currentRoute.value.fullPath !== route.fullPath ||
      (navigation.opening.value && navigation.opening.value.path !== route.fullPath);
    const tid = String(route.params.treeId ?? ''),
      bid = String(route.params.branchId ?? '');
    const oldPid = projects.currentId;
    const currentProjects = projects.projects.map((p) => p.id);
    const currentRoots = projects.order[oldPid] ?? [];
    const oldProjects = currentProjects.includes(oldPid) ? currentProjects : confirmedProjects;
    const oldTrees = currentRoots.includes(tid) ? currentRoots : confirmedRoots;
    const intent = navigating || confirmed.value?.fullPath !== route.fullPath;
    const previous = branches.currentBranchId;
    try {
      if (intent && previous && previous !== bid)
        void branches.flushQuestionDraftSync(previous).catch(() => {});
      // A confirmed, up-to-date topology already proves membership on a local jump.
      // External links, reconnects and WS invalidations must still resolve against the server.
      const cached = trees.treeDetailsById[tid];
      const invalidation = projects.invalidation;
      const summary = trees.summaries[tid];
      // A project can explicitly reopen its pending input on /app. Keep it
      // during background refreshes, but start a fresh visit in New chat.
      const requestedProject = home
        ? homeTarget || (confirmed.value?.name === 'home' ? oldPid : CHATS)
        : String(route.params.projectId ?? '');
      const known = summary?.project_id ?? requestedProject;
      // Opening the sidebar may have just fetched this row. The tree read
      // below checks the catalog revision again before the view is committed.
      const currentRow = !!(
        intent && confirmed.value && projects.branchSync && summary &&
        syncedInvalidation === invalidation && runs.wsState === 'connected' &&
        projects.isCurrent('active') && projects.isCurrent(known) && projects.rowsReady(known) &&
        projects.order[known]?.includes(tid)
      );
      const prepared =
        directoryReady ||
        currentRow ||
        (checked?.path === route.fullPath && checked.invalidation === invalidation);
      checked = undefined;
      const local = Boolean(
        intent &&
        confirmed.value &&
        syncedInvalidation === invalidation &&
        runs.wsState === 'connected' &&
        cached?.project_id === oldPid &&
        projects.isCurrent(oldPid) &&
        projects.order[oldPid]?.includes(tid) &&
        cached.catalog_revision === projects.revision &&
        cached.revision >= (summary?.revision ?? 0) &&
        cached.branches.some((n) => n.id === bid),
      );
      // Only speculate within the already authorised library. Handle revoked/moved
      // projects after resolving the active directory, even if their list failed.
      const session = branches.activeSession;
      const justOpened =
        session?.branch === bid && session.tree === tid && session.library === projects.libraryId;
      const parallel =
        !home &&
        !local &&
        known &&
        projects.hasGroup(known) &&
        (prepared ||
          justOpened ||
          (intent && runs.wsState === 'connected' && syncedInvalidation === invalidation));
      const rowsRead =
        parallel && !prepared
          ? projects.list(known).then(
              (rows) => ({ rows }),
              (error) => ({ error }),
            )
          : null;
      const treeRead =
        parallel && tid
          ? trees.loadTree(tid).then(
              (detail) => ({ detail }),
              (error) => ({ error }),
            )
          : null;
      if (intent && tid && bid && previous !== bid && !route.query.draft && !justOpened &&
          (prepared || local || parallel)) {
        branches.prepareNavigation(bid, tid);
      }
      if (!local && !prepared) await projects.refresh();
      if (stale()) return;
      if (projects.archiveOpen) void projects.refreshArchive();
      const available = projects.projects.map((p) => p.id);
      let pid = requestedProject;
      let detail = tid ? trees.treeDetailsById[tid] : undefined;
      let hidden = false;
      if (tid) {
        try {
          if (!local) {
            const result = await treeRead;
            if (result && 'error' in result) throw result.error;
            detail = result?.detail ?? (await trees.loadTree(tid));
          }
          pid = detail!.project_id;
        } catch (e) {
          if (stale()) return;
          const code = (e as { code?: string }).code;
          if (!['PROJECT_ARCHIVED', 'PENDING_DELETE', 'NOT_FOUND'].includes(code ?? '')) throw e;
          if (external) return unavailable();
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
      if (!projects.hasGroup(pid)) {
        if (external) return unavailable();
        if (route.params.projectId && intent) {
          await projects.refreshArchive();
          if (stale()) return;
          if (projects.archived.some((p) => p.id === pid)) pendingArchive = true;
          pushToast('该项目已归档或删除，已切换到其他项目', { variant: 'warning' });
        }
        const recent = projects.last();
        pid =
          oldPid && !home
            ? adjacent(oldProjects, oldPid, available)
            : recent && available.includes(recent)
              ? recent
              : available[0];
      }
      // On a new deep link the active directory and the authorized tree at
      // the same revision prove membership. Sibling rows only locate it in
      // the sidebar. A reconnect or a move still needs the full cross-check.
      const direct = external && prepared && !requestedProject && !route.query.draft &&
        detail?.project_id === pid && detail.catalog_revision === projects.revision &&
        projects.isCurrent('active') && !projects.isCurrent(pid);
      const concurrent = pid === known ? await rowsRead : null;
      if (concurrent && 'error' in concurrent) throw concurrent.error;
      const rows = home || direct
        ? []
        : local
          ? trees.trees
          : prepared && projects.isCurrent(pid)
            ? projects.order[pid].map((id) => trees.summaries[id])
            : (concurrent?.rows ?? (await projects.list(pid)));
      if (stale()) return;
      // Recheck membership if a move raced the two snapshots.
      if (
        (!home && !direct && (!projects.isCurrent('active') || !projects.isCurrent(pid))) ||
        (detail &&
          (detail.catalog_revision < projects.revision ||
            (!direct && !rows.some((t) => t.id === tid && t.revision <= detail!.revision))))
      ) {
        if (++inconsistentReads >= 4) throw new Error('项目列表一直在变动，请刷新页面');
        projects.invalidate();
        return;
      }
      inconsistentReads = 0;
      const members = new Set(rows.map((t) => t.id));
      for (const cached of Object.values(trees.treeDetailsById)) {
        if (
          !projects.hasGroup(cached.project_id) ||
          (!home && !direct && cached.project_id === pid && !members.has(cached.id))
        ) {
          if ((cached.id === tid && hidden) || !projects.hasGroup(cached.project_id))
            forget(cached.id);
          else
            void trees.loadTree(cached.id).catch((e) => {
              if (['PROJECT_ARCHIVED', 'NOT_FOUND', 'PENDING_DELETE'].includes(e.code))
                forget(cached.id);
            });
        }
      }
      if (
        justOpened &&
        session === branches.activeSession &&
        (hidden || session.project !== pid || detail?.root_branch_id !== bid)
      ) {
        session.action = undefined;
        session.state = 'invalid';
        session.error = '目标会话已移动或不可用，请先复制刚才输入的文字。';
        if (confirmed.value?.fullPath !== route.fullPath) {
          pushToast(session.error, { variant: 'warning' });
          navigation.cancel();
        }
        return;
      }
      if (hidden || (trees.currentTreeId && trees.currentTreeId !== tid)) closePanorama();
      // The home URL only selects the destination for the first question.
      if (
        !home &&
        !detail &&
        rows.length &&
        (intent || hidden || pid !== oldPid || !!route.params.treeId)
      ) {
        const recent = projects.recent(pid);
        // A hidden draft is a fallback only when no published chat remains.
        const next =
          hidden && pid === oldPid
            ? adjacent(oldTrees, tid, [...members].filter((id) => id !== projects.chatDraftId))
            : recent?.treeId;
        const row = rows.find((t) => t.id === next) ?? rows[0];
        const remembered =
          recent &&
          row.id === recent.treeId &&
          typeof recent.branchId === 'string' &&
          !(hidden && pid === oldPid);
        const target = childPath(
          row.id,
          remembered ? recent.branchId : row.root_branch_id,
          remembered && typeof recent.draftId === 'string' ? recent.draftId : undefined,
        );
        checked = { path: router.resolve(target).fullPath, invalidation };
        await navigation.replace(target);
        return;
      }
      if (detail) {
        const node = detail.branches.find((n) => n.id === bid);
        if (!node) {
          if (external) return unavailable();
          pushToast('找不到这个分支，可能已被删除', { variant: 'warning' });
          await navigation.replace(branchPath(tid, detail.root_branch_id));
          return;
        }
        for (const n of detail.branches) delete runs.knownDeletedBranchIds[n.id];
        const token = typeof route.query.draft === 'string' ? route.query.draft : '';
        const child = intent && token ? await branches.resolveChild(bid, token) : null;
        if (stale()) return;
        if (intent && token && !child) {
          const created = await branches.createdFromDraft(bid, token);
          if (stale()) return;
          if (created) {
            const refreshed = await trees.loadTree(tid, true);
            if (stale()) return;
            if (refreshed.branches.some((b) => b.id === created && b.parent_branch_id === bid)) {
              await navigation.replace(branchPath(tid, created));
              return;
            }
          }
          if (external) return unavailable();
          void branches.loadChildIndex(tid);
          await navigation.replace(branchPath(tid, bid));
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
        const moved = !intent && oldPid !== pid;
        const locate = intent && !(external && reloading);
        const reveal = () => {
          const draft = branches.childSession;
          projects.reveal(pid, tid, draft ? draft.draftId ?? draft.key : bid);
          if (projects.treeMode) trees.expandAncestors(bid, !!token);
          void nextTick(
            () =>
              !stale() &&
              document
                .getElementById(child ? 'draft-row-' + child.key : 'branch-row-' + bid)
                ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' }),
          );
        };
        if (direct) {
          const revision = detail.revision;
          void projects.list(pid).then((siblings) => {
            if (stale() || !canRead() || projects.invalidation !== invalidation) return;
            if (!projects.isCurrent('active') || !projects.isCurrent(pid) ||
                !siblings.some((t) => t.id === tid && t.revision <= revision)) {
              projects.invalidate();
              return;
            }
            confirmedRoots = siblings.map((t) => t.id);
            if (locate) reveal();
          }).catch(() => {
            // The sidebar owns its local retry. Keep the verified view usable.
          });
        } else if (locate || moved) {
          reveal();
        }
      } else {
        if (!home && pid === CHATS) {
          // Archiving the last chat must never route to a synthetic project.
          homeTarget = CHATS;
          await navigation.replace({ name: 'home' });
          return;
        }
        if (!home && route.params.projectId !== pid) {
          const target = { name: 'project', params: { projectId: pid } };
          checked = { path: router.resolve(target).fullPath, invalidation };
          await navigation.replace(target);
          return;
        }
        if (intent || oldPid !== pid) projects.remember(pid);
        if (
          homeTarget === pid ||
          (!home && (intent || oldPid !== pid) && (!external || !reloading))
        )
          projects.reveal(pid);
        if (home) homeTarget = '';
        branches.activateChild(null);
        if (!home || intent || oldPid !== pid) trees.activate(null);
        branches.currentBranchId = null;
        branches.setSecondaryBranch(null);
        branches.syncActiveSubscriptions();
      }
      recovery.reset();
      confirmedProjects = available;
      confirmedRoots = [...members];
      syncedInvalidation = invalidation;
      syncError.value = '';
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
      if (revoked.value) return;
      if (!canRead() || interruptedRead(e)) {
        if (canRead()) recovery.schedule();
        else foreground = true;
        return;
      }
      if (intent && confirmed.value !== route) failure.value = message;
      else syncError.value = message;
    } finally {
      if (running === seq) {
        if (confirmed.value !== route) branches.discardNavigation();
        running = 0;
        if (replay) {
          replay = false;
          schedule();
        }
      }
    }
  }

  function schedule() {
    if (!canRead() || !ready || disposed || revoked.value) return;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (running) {
        replay = true;
        return;
      }
      // A navigation may already have validated this very catalog event.
      if (!foreground && !recovering.value && syncedInvalidation === projects.invalidation) return;
      recover(foreground);
    }, 35);
  }

  function prepareForeground() {
    projects.restartReads();
    projects.expireLists();
    if (settings.isInitialized) void settings.refreshCapabilities().catch(() => {});
  }

  function recover(restore: boolean, force = false) {
    const recovery = ++recoveryId;
    foreground = false;
    if (restore) prepareForeground();
    const views =
      restore && runs.wsState === 'connected' ? runs.syncVisibleBranches(force) : undefined;
    void Promise.all([sync(), views]).finally(() => {
      if (recovery === recoveryId) recovering.value = false;
    });
  }

  // A manual retry must supersede a stuck foreground read. Visibility and WS
  // notifications still coalesce normally and never reset a navigation timer.
  function retryRecovery() {
    if (!canRead() || !ready || disposed || revoked.value) return;
    clearTimeout(timer);
    replay = false;
    inconsistentReads = 0;
    syncError.value = '';
    recovering.value = true;
    recover(true, true);
  }

  // Backgrounding and temporary machine outages share the same subscription owner.
  // An ordinary renewal or an authorization failure must not start a reconnect loop.
  let suspended = false;
  function suspend() {
    if (revoked.value || (suspended && runs.wsState === 'disconnected')) return;
    if (!ready || runs.wsState !== 'disconnected' || endpoint?.available.value === false) {
      suspended = true;
      runs.disposeWs();
    }
  }
  function visible() {
    if (document.visibilityState !== 'visible') return suspend();
    if (!ready || !canRead()) return;
    if (suspended) {
      suspended = false;
      // The new subscription acknowledgement owns the branch snapshot, even
      // when it arrives before the coalesced directory refresh.
      foreground = false;
      prepareForeground();
      runs.initWs();
    } else {
      if (recovering.value && !foreground) return;
      foreground = true;
    }
    recovering.value = true;
    branches.flushPendingReadMarks();
    branches.syncVisibleReadState();
    schedule();
  }
  if (endpoint) {
    // canRead resumes only the selected, authorised workspace once it is visible.
    watch(
      endpoint.available,
      (available) => {
        if (!available) suspend();
      },
      { flush: 'sync' },
    );
  }
  function online() {
    // A mobile network change can leave a dead socket reporting OPEN.
    if (!canRead() || document.hidden || recovering.value || runs.wsState !== 'connected') return;
    suspend();
    visible();
  }

  // A new connection needs a fresh snapshot even when the panes did not change.
  watch(
    () => (runs.wsState === 'connected' ? branches.visibleBranchIds() : null),
    (ids, previous) => {
      if (!ids || (ids.length === previous?.length && ids.every((id, i) => id === previous[i])))
        return;
      if (ids.length || previous?.length) getWsClient(pinia).setViewing(ids);
    },
    { immediate: true },
  );
  watch(activeMachine, (active) => {
    if (!ready || disposed || revoked.value) return;
    if (!active) {
      foreground=true;
      runs.syncSubscriptions([]);
    } else {
      branches.syncActiveSubscriptions();
      branches.syncVisibleReadState();
    }
  },{flush:'sync'});
  let refreshAfterCheck = false;
  watch(
    () => auth.failed,
    (failed) => {
      if (failed && ready) refreshAfterCheck = true;
    },
    { flush: 'sync' },
  );
  // During bootstrap a new session check supersedes the entire set of reads.
  // Keep a mounted workspace intact and only resume the work that was stopped.
  watch(
    canRead,
    (allowed) => {
      if (disposed || revoked.value) return;
      if (!allowed) {
        recovery.reset();
        branches.discardNavigation();
        settingsGeneration++;
        settingsRecovery.reset();
        if (!ready) {
          startup++;
          projects.restartReads();
        }
        return;
      }
      wakeCommandReads();
      loadSettings();
      if (!ready) {
        void start();
      } else if (suspended || foreground || refreshAfterCheck) {
        foreground = true;
        if (refreshAfterCheck) {
          refreshAfterCheck = false;
          if (settings.isInitialized) void settings.refreshSettings().catch(() => {});
        }
        visible();
      }
    },
    { flush: 'sync' },
  );
  function resume(event: PageTransitionEvent) {
    if (event.persisted) visible();
  }
  function clearWorkspace() {
    if (revoked.value) return;
    recovery.reset();
    settingsRecovery.reset();
    device.retire();
    generation++;
    startup++;
    recoveryId++;
    revoked.value = true;
    suspended = pendingArchive = foreground = replay = false;
    recovering.value = false;
    syncError.value = '';
    checked = navigation.opening.value = undefined;
    clearToasts();
    ready = false;
    clearTimeout(timer);
    closePanorama();
    runs.disposeWs();
    runs.setBranchRefreshHook(null);
    runs.resetAll();
    branches.resetAll();
    trees.resetAll();
    usage.resetAll(true);
    settingsPage.visible.value = false;
    settingsPage.target.value = undefined;
    settings.resetBackendCache();
    projects.revoke();
    const history = router.options.history;
    if (history.state.curioSettings) {
      history.replace(history.location, { ...history.state, curioSettings: null });
    }
    confirmed.value = undefined;
    confirmedChild.value = null;
    failure.value = '';
  }
  watch(
    () => runs.wsState,
    (state, previous) => {
      if (state === 'connected' && previous === 'reconnecting') {
        recovering.value = true;
        foreground = false; // The new subscription will refresh each view.
        schedule();
      }
    },
  );
  watch(() => projects.invalidation, schedule);
  watch(router.currentRoute, (to, from) => {
    branches.discardNavigation();
    if (to.name !== 'home') homeTarget = '';
    if (revoked.value) return;
    if (settingsPage.handleRoute(to, from)) {
      if (confirmed.value?.fullPath === to.fullPath) confirmed.value = to;
      return;
    }
    if (ready) void sync(true);
  });

  function retry() {
    if (revoked.value) return;
    projects.restartReads();
    if (!ready) return void start();
    navigation.begin(router.currentRoute.value);
    void sync(true);
  }
  async function start(initial?: WorkspaceReads) {
    if (!canRead() || disposed || revoked.value) return;
    const id = ++startup;
    const current = () => !disposed && startup === id && !revoked.value && canRead();
    try {
      navigation.begin(router.currentRoute.value);
      runs.setBranchRefreshHook((branch, request) =>
        branches.refreshBranchIfLoaded(branch, request),
      );
      const started = initial?.started ?? performance.now();
      await Promise.all([router.isReady(), projects.refresh('active', initial ?? 'startup')]);
      if (!current()) return;
      measureRemote('directory', started);
      recovery.reset();
      ready = true;
      suspended = auth.masked || document.hidden;
      if (!suspended) runs.initWs();
      await sync(true, true);
    } catch (e) {
      if (!current()) return;
      if (interruptedRead(e)) {
        projects.restartReads();
        recovery.schedule();
        return;
      }
      failure.value = e instanceof Error ? e.message : '页面加载失败，请重试';
    }
  }
  onMounted(() => {
    document.addEventListener('visibilitychange', visible);
    if (endpoint) window.addEventListener('online', online);
    window.addEventListener('pagehide', suspend);
    window.addEventListener('pageshow', resume);
    if(!endpoint) window.addEventListener(accessDenied, clearWorkspace);
    if(!endpoint) window.addEventListener(libraryChanged, clearWorkspace);
    const initial = activeMachine.value ? takeReads?.() : undefined;
    loadSettings(initial);
    void start(initial);
  });
  onBeforeUnmount(() => {
    disposed = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', visible);
    window.removeEventListener('online', online);
    window.removeEventListener('pagehide', suspend);
    window.removeEventListener('pageshow', resume);
    window.removeEventListener(accessDenied, clearWorkspace);
    window.removeEventListener(libraryChanged, clearWorkspace);
    clearWorkspace();
    projects.dispose();
  });
  return {
    confirmed,
    confirmedChild,
    openHome,
    settingsPage,
    settingsError,
    loadSettings,
    failure,
    retry,
    navigation,
    syncError,
    retryRecovery,
    revoked,
  };
}
