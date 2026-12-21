import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import './style.css';
import { useAuthStore } from '@/stores/auth';
import router from '@/router';
import { guardIdentity } from '@/router/identity';

if (__RUN_MODE__ === 'mock') {
  void import('./api/mock/bootstrap').then(({ startMock }) => startMock());
} else {
  const session = createPinia();
  const auth = useAuthStore(session);
  guardIdentity(router, auth);
  if (__RUN_MODE__ === 'development' && import.meta.hot) {
    const hot = import.meta.hot;
    void import('./lib/developmentReload').then(({ protectReload }) => protectReload(hot, auth));
  }
  createApp(App).use(session).use(router).mount('#root');
}
