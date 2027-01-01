import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { installLayoutStyles } from '@/lib/workspaceLayout';
import { installButtonPress } from '@/lib/buttonPress';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import '@/style.css';

// A shared bundle can also be imported by the isolated preview document.
if (document.getElementById('root')) {
  installLayoutStyles(document.documentElement);
  installButtonPress();
  document.getElementById('startup')?.remove();
  createApp(IntroductionPage, { portal: true }).use(createPinia()).mount('#root');
}
