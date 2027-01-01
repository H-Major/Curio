import { createApp, defineAsyncComponent, h, watch } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import './style.css';
import { useAuthStore } from '@/stores/auth';
import { createAppRouter } from '@/router';
import { guardIdentity } from '@/router/identity';
import { localHttpOnly } from '@/lib/publicDomains';
import { APP_VERSION } from '@/lib/appVersion';
import { installLayoutStyles } from '@/lib/workspaceLayout';
import { installButtonPress } from '@/lib/buttonPress';
import { installKeyboardViewport } from '@/lib/keyboardViewport';

import { experience, experienceKey } from './lib/experience';
import type { Authenticated } from '@/types/auth';

// A running dev server can hot-reload index.html before it reloads its Vite config.
if (__RUN_MODE__ === 'development') document.title = `Curio·${APP_VERSION}`;

function introduction() {
  // Keep the invitation handling synchronous. Only the public landing page needs the demo UI.
  const IntroductionPage = defineAsyncComponent(async () => {
    try {
      return (await import('./components/views/IntroductionPage.vue')).default;
    } catch {
      return () => h('button', { onClick: () => location.reload() }, '介绍页加载失败，重新打开');
    } finally {
      document.getElementById('startup')?.remove();
    }
  });
  const page = createApp(IntroductionPage);
  // Following another invitation while already on the introduction only changes the fragment.
  function newInvitation() {
    if (!location.hash.startsWith('#demo=')) return;
    page.unmount();
    introduction();
  }
  const open = (view: Authenticated) => {
    page.unmount();
    mountWorkspace(view);
  };
  if (
    __RUN_MODE__ === 'mock' &&
    (location.hash.startsWith('#demo=') || history.state?.demoIntent)
  ) {
    void import('./api/mock/bootstrap').then(({ mockExperience }) => {
      const demo = mockExperience(() => page.unmount());
      if (demo) page.provide(experienceKey, demo).onUnmount(demo.dispose);
      mount();
    });
    return;
  }
  const demo = experience(open);
  if (demo) page.provide(experienceKey, demo).onUnmount(demo.dispose);
  mount();
  function mount() {
    window.addEventListener('hashchange', newInvitation);
    page.onUnmount(() => window.removeEventListener('hashchange', newInvitation));
    page.mount('#root');
  }
}

function mountWorkspace(view?: Authenticated) {
  const router = createAppRouter();
  const session = createPinia();
  const auth = useAuthStore(session);
  if (view) {
    router.options.history.replace('/app');
    auth.adoptDemo(view);
  }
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
        { once: true, immediate: !!view },
      );
    }
  }
  createApp(App).use(session).use(router).mount('#root');
}

// A shared bundle can also be imported by the isolated preview document.
if (document.getElementById('root')) {
  installLayoutStyles(document.documentElement);
  installButtonPress();
  installKeyboardViewport();

  if (location.pathname === '/' && !localHttpOnly()) introduction();
  else if (__RUN_MODE__ === 'mock')
    void import('./api/mock/bootstrap').then(({ startMock }) => startMock());
  else mountWorkspace();
}
