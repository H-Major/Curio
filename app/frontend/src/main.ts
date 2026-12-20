import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import './style.css';

if (__MOCK_WORKSPACE__) {
  void import('./api/mock/bootstrap').then(({ startMock }) => startMock());
} else {
  createApp(App).use(createPinia()).mount('#app');
}
