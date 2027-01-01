import { experience } from '@/lib/experience';
import { IdentityClient } from '../auth';
import { mockVisitor } from './experience';
import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from '@/App.vue';
import { createAppRouter } from '@/router';
import { guardIdentity } from '@/router/identity';
import { identityFetch, useAuthStore } from '@/stores/auth';
import { setTransportForTest } from '../transport';
import { MockCurioServer } from './mockServer';
import { MockIdentityServer } from './identity';

export async function startMock() {
  // Keep the demo user's device preferences across page reloads.
  const router = createAppRouter();
  const server = new MockIdentityServer(Date.now, '09ea22e0-3aa8-44be-b160-b39700e7780a');
  const pinia = createPinia();
  const app = createApp(App).provide(identityFetch, server.browser()).use(pinia);
  const auth = useAuthStore(pinia);
  const password = crypto.randomUUID();
  await auth.check();
  await auth.client.setup({
    password,
    password_confirm: password,
  });
  await auth.check();
  await auth.client.login({ password, remember: false });
  setTransportForTest(new MockCurioServer({ persist: true, speechInstalled: () => server.speechInstalled }));
  guardIdentity(router, auth);
  app.use(router).mount('#root');
}

export function mockExperience(close: () => void) {
  const { fetch, transport } = mockVisitor();
  return experience((view) => {
    close();
    const router = createAppRouter();
    const pinia = createPinia();
    const app = createApp(App).provide(identityFetch, fetch).use(pinia);
    const auth = useAuthStore(pinia);
    auth.adoptDemo(view);
    setTransportForTest(transport);
    router.options.history.replace('/app');
    guardIdentity(router, auth);
    app.use(router).mount('#root');
  }, new IdentityClient(fetch));
}
