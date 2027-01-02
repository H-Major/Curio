import { createApp, h, shallowRef } from 'vue';
import { createPinia, disposePinia } from 'pinia';
import { createMemoryHistory, createRouter } from 'vue-router';
import { identityFetch } from '@/stores/auth';
import { disableDevicePersistence } from '@/lib/devicePreferences';
import { setIsolatedTransport } from '@/api/transport';
import { displayTextKey } from '@/lib/displayText';
import { translateIntro } from '@/components/intro/language';
import { demoTransport } from './transport';
import type { DemoFrame, DemoState } from './frame';
import DemoStage from './DemoStage.vue';
import '@/style.css';

export async function mountDemo(frame: DemoFrame) {
  const state = shallowRef<DemoState>();
  const pinia = createPinia();
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', name: 'branch', component: DemoStage }],
  });
  const app = createApp(
    () =>
      state.value &&
      h(DemoStage, {
        key: JSON.stringify([state.value.english, state.value.tools?.playing]),
        snapshot: state.value,
      }),
  );
  app.provide(identityFetch, async () => {
    throw new Error('No identity in preview');
  });
  app.provide(displayTextKey, (text) => translateIntro(text, !!state.value?.english));
  app.use(pinia);
  disableDevicePersistence(pinia);
  setIsolatedTransport(demoTransport(state), pinia);
  app.use(router);
  await router.isReady();
  if (!frame.isConnected) {
    disposePinia(pinia);
    return;
  }
  const root = document.createElement('div');
  root.id = 'root';
  root.style.height = '100dvh';
  document.documentElement.classList.add('dark');
  document.body.append(root);
  app.mount(root);
  frame.disposeDemo = () => {
    app.unmount();
    disposePinia(pinia);
    delete frame.renderDemo;
    delete frame.disposeDemo;
  };
  frame.renderDemo = (snapshot) => {
    const root = document.documentElement;
    root.toggleAttribute('data-mobile-layout', !!snapshot.mobile);
    root.lang = snapshot.english ? 'en' : 'zh-CN';
    if (snapshot.mobile || snapshot.model) delete root.dataset.curioChrome;
    else root.dataset.curioChrome = 'macos';
    if (snapshot.mobile && !snapshot.model) root.style.setProperty('--workspace-top-inset', '56px');
    else root.style.removeProperty('--workspace-top-inset');
    state.value = snapshot;
  };
  frame.dispatchEvent(new Event('demo-ready'));
}
