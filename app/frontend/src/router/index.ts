import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router';

import AccessPage from '@/components/auth/AccessPage.vue';
import { accessRoutes } from './identity';

export const routes: RouteRecordRaw[] = [
  ...accessRoutes.map((name) => ({ path: '/' + name, name, component: AccessPage })),
  {
    path: '/',
    name: 'home',
    component: () => import('@/components/views/HomeWorkspaceView.vue'),
  },
  {
    path: '/projects/:projectId',
    name: 'project',
    component: () => import('@/components/views/EmptyWorkspaceView.vue'),
  },
  {
    path: '/trees/:treeId/branches/:branchId',
    name: 'branch',
    component: () => import('@/components/views/BranchWorkspaceView.vue'),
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
