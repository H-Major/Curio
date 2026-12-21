import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router';

import AccessPage from '@/components/auth/AccessPage.vue';
import { accessRoutes } from './identity';

const views = {
  home: () => import('@/components/views/HomeWorkspaceView.vue'),
  project: () => import('@/components/views/EmptyWorkspaceView.vue'),
  branch: () => import('@/components/views/BranchWorkspaceView.vue'),
};

// Prime only the route's static code. Vue Router still owns navigation.
export function warmRoute(name: unknown) {
  if (name === 'home' || name === 'project' || name === 'branch')
    void views[name]().catch(() => {});
}

export const routes: RouteRecordRaw[] = [
  ...accessRoutes.map((name) => ({ path: '/' + name, name, component: AccessPage })),
  {
    path: '/',
    name: 'home',
    component: views.home,
  },
  {
    path: '/projects/:projectId',
    name: 'project',
    component: views.project,
  },
  {
    path: '/trees/:treeId/branches/:branchId',
    name: 'branch',
    component: views.branch,
    props: true,
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: { name: 'home' },
  },
];

export const router = createRouter({
  history: createWebHistory(),
  routes,
});

export default router;
