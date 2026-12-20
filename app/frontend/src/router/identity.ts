import type { RouteLocationResolved, RouteLocationAsRelativeGeneric, Router } from 'vue-router';
import type { useAuthStore } from '@/stores/auth';

export const accessRoutes = ['login', 'register', 'recover', 'setup'] as const;
export type AccessRoute = (typeof accessRoutes)[number];
export function accessRoute(name: unknown): name is AccessRoute {
  return accessRoutes.some((route) => name === route);
}

const id = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
function valid(value: unknown): value is string {
  return typeof value === 'string' && id.test(value);
}

// Store only identifiers. Never redirect to a user-provided URL or forward its query.
export function safeTarget(
  to: Pick<RouteLocationResolved, 'params' | 'name' | 'query' | 'hash'>,
): RouteLocationAsRelativeGeneric {
  const { projectId, treeId, branchId } = to.params;
  const { draft } = to.query;
  if (!to.hash && !Object.keys(to.query).length && to.name === 'project' && valid(projectId)) {
    return { name: 'project', params: { projectId } };
  }
  if (
    !to.hash &&
    to.name === 'branch' &&
    valid(treeId) &&
    valid(branchId) &&
    Object.keys(to.query).every((k) => k === 'draft') &&
    (draft === undefined || valid(draft))
  ) {
    return { name: 'branch', params: { treeId, branchId }, query: draft ? { draft } : {} };
  }
  return { name: 'home' };
}

// Installed before the router. In particular the initial navigation cannot import
// a protected view (or its stores) while the session is being looked up.
export function guardIdentity(router: Router, auth: ReturnType<typeof useAuthStore>) {
  let first = true;
  return router.beforeEach(async (to) => {
    const external = first;
    first = false;
    if (!auth.view && !auth.failed) await auth.check();
    const view = auth.view;
    const guest = accessRoute(to.name);
    if (view?.state === 'authenticated') {
      if (guest) return { name: 'home', replace: true };
      if (external) {
        const safe = safeTarget(to);
        if (router.resolve(safe).fullPath !== to.fullPath) return { ...safe, replace: true };
      }
      return true;
    }
    const needsSetup = view?.state === 'anonymous' && view.entry === 'local' && view.setup_required;
    const page = needsSetup ? 'setup' : guest && to.name !== 'setup' ? to.name : 'login';
    if (to.name !== page || to.hash || Object.keys(to.query).length)
      return { name: page, replace: true };
    return true;
  });
}
