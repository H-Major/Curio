import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    path: '/',
    name: 'home',
    component: () => import('@/components/views/EmptyWorkspaceView.vue'),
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
