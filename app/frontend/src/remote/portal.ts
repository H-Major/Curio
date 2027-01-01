import { createApp, defineAsyncComponent } from 'vue';
import { createPinia } from 'pinia';
import { installLayoutStyles } from '@/lib/workspaceLayout';
import { installButtonPress } from '@/lib/buttonPress';
import { installKeyboardViewport } from '@/lib/keyboardViewport';
import '@/style.css';

// A shared bundle can also be imported by the isolated preview document.
if (document.getElementById('root')) {
  installLayoutStyles(document.documentElement);
  installButtonPress();
  const connecting = location.pathname === '/connect';
  if (connecting) installKeyboardViewport();
  const handoff = connecting
    ? (new URLSearchParams(location.hash.slice(1)).get('handoff') ?? undefined)
    : undefined;
  if (connecting && location.hash) history.replaceState(null, '', '/connect');
  const Page = defineAsyncComponent(async () => {
    if (connecting) return (await import('./Portal.vue')).default;
    const intro = await import('@/components/views/IntroductionPage.vue');
    document.getElementById('startup')?.remove();
    return intro.default;
  });
  createApp(Page, connecting ? { handoff } : { portal: true })
    .use(createPinia())
    .mount('#root');
}
