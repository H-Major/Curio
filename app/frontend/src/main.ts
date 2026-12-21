import { createApp, watch } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import IntroductionPage from './components/views/IntroductionPage.vue';
import './style.css';
import { useAuthStore } from '@/stores/auth';
import router from '@/router';
import { guardIdentity } from '@/router/identity';

// Keep the public overview independent of session checks and demo account setup.
if (location.pathname === '/') {
  document.documentElement.classList.remove('dark');
  createApp(IntroductionPage).mount('#root');
  document.getElementById('startup')?.remove();
} else if (__RUN_MODE__ === 'mock') {
  void import('./api/mock/bootstrap').then(({ startMock }) => startMock());
} else {
  const session = createPinia();
  const auth = useAuthStore(session);
  guardIdentity(router, auth);
  if (__RUN_MODE__ === 'development') {
    const hot = import.meta.hot;
    if (hot) {
      void import('./lib/developmentReload').then(({ protectReload }) => protectReload(hot, auth));
    } else {
      // Do not pull the workspace stores into the login page.
      watch(
        () => auth.view?.state === 'authenticated',
        () =>
          void import('./lib/developmentReload').then(({ watchPublicBuilds }) =>
            watchPublicBuilds(auth),
          ),
        { once: true },
      );
    }
  }
  createApp(App).use(session).use(router).mount('#root');
}
