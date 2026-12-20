import { createApp } from 'vue';
import { createPinia } from 'pinia';
import Workspace from '@/Workspace.vue';
import router from '@/router';
import { setTransportForTest } from '../transport';
import { MockCurioServer } from './mockServer';

export function startMock() {
  setTransportForTest(new MockCurioServer({ persist: true }));
  createApp(Workspace).use(createPinia()).use(router).mount('#app');
}
