import { createApp, ref } from 'vue';
import { createPinia, disposePinia, type Pinia } from 'pinia';
import { createMemoryHistory, createRouter } from 'vue-router';
import { routes } from '@/router/routes';
import { attachMachine, voiceDeviceKey, type MachineEndpoint } from './scope';
import { controlsKey, layerKey, type Controls } from './controller';
import { useProjectStore } from '@/stores/project';
import { useAuthStore } from '@/stores/auth';
import { startWorkspaceReads, getWsClient } from '@/api/transport';
import { hasLocalWork } from '@/composables/useLauncherUpdates';
import { installLayoutStyles } from '@/lib/workspaceLayout';
import Workspace from '@/Workspace.vue';

export interface MountOptions {
  endpoint: MachineEndpoint;
  controls: Controls;
  voiceDevice?: Pinia;
}
export interface Handle {
  projectColor?: (project: string) => string | undefined;
  jump?: (treeId: string, branchId: string) => void;
  setActive: (active: boolean) => void;
  available?: (ready: boolean) => void;
  dirty?: () => boolean;
  dispose: () => void;
}

export async function mount(
  root: ShadowRoot | HTMLElement,
  options: MountOptions,
): Promise<Handle> {
  const { endpoint: source, controls } = options;
  // A compatibility build can carry a different Vue runtime. Mirror visibility
  // inside this runtime, so changing tabs disposes subscriptions here as well.
  let retiring = false;
  const endpoint: MachineEndpoint = {
    ...source,
    active: ref(source.active.value),
    available: ref(source.available.value),
    get base() {
      return source.base;
    },
    revoke: () => {
      if (!retiring) source.revoke();
    },
  };
  const pinia = createPinia();
  attachMachine(pinia, endpoint);
  const history = createMemoryHistory();
  const router = createRouter({ routes, history });
  const content = document.createElement('div');
  const overlay = document.createElement('div');
  content.style.height = '100%';
  const app = createApp(Workspace, { takeReads: () => startWorkspaceReads(pinia) });
  if (options.voiceDevice) app.provide(voiceDeviceKey, options.voiceDevice);
  app.provide(controlsKey, controls).provide(layerKey, overlay).use(pinia);
  const auth = useAuthStore(pinia);
  const stopStyles = root instanceof ShadowRoot ? installLayoutStyles(content, overlay) : undefined;
  let mounted = false;
  const dispose = () => {
    if (retiring) return;
    retiring = true;
    if (mounted) app.unmount();
    endpoint.available.value = false;
    auth.client.clear();
    disposePinia(pinia);
    history.destroy();
    stopStyles?.();
    content.remove();
    overlay.remove();
  };
  try {
    await router.replace('/app');
    app.use(router);
    await router.isReady();
    root.append(content, overlay);
    const vm = app.mount(content) as unknown as { hasEdits?: () => boolean };
    mounted = true;
    return {
      projectColor(project) {
        return (
          useProjectStore(pinia).projects.find((p) => p.id === project)?.icon_color ?? undefined
        );
      },
      jump(treeId, branchId) {
        void router.push({ name: 'branch', params: { treeId, branchId } });
      },
      setActive(active) {
        endpoint.active.value = active;
      },
      available(ready) {
        const previous = endpoint.available.value;
        endpoint.available.value = ready;
        if (!ready) getWsClient(pinia).disconnect();
        if (ready && !previous) getWsClient(pinia).reconnect();
      },
      dirty() {
        return vm.hasEdits?.() || hasLocalWork(pinia);
      },
      dispose,
    };
  } catch (err) {
    dispose();
    throw err;
  }
}
