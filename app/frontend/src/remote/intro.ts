import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { installButtonPress } from '@/lib/buttonPress';
import IntroductionPage from '@/components/views/IntroductionPage.vue';
import '@/style.css';

installButtonPress();
document.getElementById('startup')?.remove();
createApp(IntroductionPage, { portal: true }).use(createPinia()).mount('#root');
