import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import './style.css';
import { useAuthStore } from '@/stores/auth';
import router from '@/router';
import { guardIdentity } from '@/router/identity';

if (__MOCK_WORKSPACE__) {
  void import('./api/mock/bootstrap').then(({ startMock }) => startMock());
} else {
  const session = createPinia();
  guardIdentity(router, useAuthStore(session));
  createApp(App).use(session).use(router).mount('#app');
}
