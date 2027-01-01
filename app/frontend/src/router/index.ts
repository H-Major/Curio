import { createRouter, createWebHistory } from 'vue-router';
import { routes } from './routes';
export * from './routes';

// Loading shared UI in an embedded document must not touch browser history.
export function createAppRouter() {
  return createRouter({ history: createWebHistory(), routes });
}
