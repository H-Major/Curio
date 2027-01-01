import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { installLayoutStyles } from '@/lib/workspaceLayout';
import { installButtonPress } from '@/lib/buttonPress';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import '@/style.css';

installLayoutStyles(document.documentElement);
installButtonPress();
document.getElementById('startup')?.remove();
createApp(IntroductionPage, { portal: true }).use(createPinia()).mount('#root');
