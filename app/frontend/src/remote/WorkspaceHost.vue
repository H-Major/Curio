<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue';
import { idPath, type Gateway } from './protocol';
import type { Tab } from './connection';
import type { Controls } from './controller';
import type { mount } from './mount';

const props = defineProps<{ tab: Tab; gateway: Gateway; controls: Controls }>();
const root = ref<HTMLDivElement>();
const failed = ref(false);
let retired = false;
let loaded: ReturnType<typeof mount> | undefined;
interface Bundle {
  mount: number;
  build_id: string;
  projection_id: string;
  api_protocol_major: number;
  entry: string;
  styles: string[];
  assets: { path: string; mime: string; size: number }[];
}
async function attach() {
  const { tab, gateway, controls } = props;
  const endpoint = tab.endpoint;
  const generation = tab.generation;
  const link = tab.link;
  if (!endpoint || !link || !root.value || loaded) return;
  const live = () => !retired && tab.generation === generation && endpoint === tab.endpoint;
  let load: typeof mount;
  let layer: ShadowRoot | HTMLElement = root.value;
  failed.value = false;
  try {
    if (link.renderer === 'host') {
      const bundle = await gateway.call<Bundle>('/links/' + idPath(link.link_id) + '/bundle');
      if (!live()) return;
      if (
        bundle.mount !== 1 ||
        !bundle.projection_id ||
        bundle.api_protocol_major !== link.peer_version?.api_protocol_major
      )
        throw Error();
      const base = gateway.base + '/bundles/' + idPath(bundle.build_id) + '/';
      function asset(path: string, kind: 'style' | 'module') {
        if (
          !/^assets\/[a-zA-Z0-9._-]+$/.test(path) ||
          !bundle.assets.some(
            (a) =>
              a.path === path &&
              (kind === 'style'
                ? a.mime === 'text/css'
                : ['application/javascript', 'text/javascript'].includes(a.mime)),
          )
        )
          throw new Error();
        return base + path;
      }
      const shadow = root.value.shadowRoot ?? root.value.attachShadow({ mode: 'open' });
      shadow.replaceChildren();
      layer = shadow;
      const styles = bundle.styles.map(
        (path) =>
          new Promise<void>((resolve, reject) => {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = asset(path, 'style');
            link.onload = () => resolve();
            link.onerror = () => reject(new Error());
            shadow.append(link);
          }),
      );
      const mod = await import(/* @vite-ignore */ asset(bundle.entry, 'module'));
      await Promise.all(styles);
      load = mod.mount;
    } else load = (await import('./mount')).mount;
    if (!live()) return;
    loaded = load(layer, { endpoint, controls });
    const handle = await loaded;
    if (!live()) {
      handle.dispose();
      return;
    }
    tab.handle = handle;
    handle.setActive(endpoint.active.value);
    handle.available(endpoint.available.value);
  } catch {
    loaded = undefined;
    if (live()) failed.value = true;
  }
}
onMounted(attach);
onBeforeUnmount(() => {
  retired = true;
});
</script>
<template>
  <div ref="root" class="h-full w-full" />
  <div v-if="failed" class="absolute inset-0 grid place-content-center gap-3 text-center">
    <p>无法加载此电脑的工作区，请确认两端已升级。</p>
    <button class="rounded-md p-2 underline" @click="attach">重新加载</button>
  </div>
</template>
