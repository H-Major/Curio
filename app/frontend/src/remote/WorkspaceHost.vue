<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue';
import { getActivePinia } from 'pinia';
import { L, type Gateway } from './protocol';
import type { Tab } from './connection';
import type { Controls } from './controller';
import type { mount } from './mount';

const props = defineProps<{ tab: Tab; gateway: Gateway; controls: Controls }>();
const voiceDevice = props.gateway.base === L ? getActivePinia() : undefined;
const root = ref<HTMLDivElement>();
const failed = ref(false);
let retired = false;
let loaded: ReturnType<typeof mount> | undefined;
const lifetime = new AbortController();
async function attach() {
  const { tab, gateway, controls } = props;
  const endpoint = tab.endpoint;
  const generation = tab.generation;
  const link = tab.link;
  if (!endpoint || !link || !root.value || loaded) return;
  const live = () =>
    !retired &&
    tab.generation === generation &&
    endpoint === tab.endpoint &&
    tab.link?.link_id === link.link_id &&
    tab.link?.projection_id === link.projection_id &&
    tab.link?.build_id === link.build_id;
  let load: typeof mount;
  let layer: ShadowRoot | HTMLElement = root.value;
  failed.value = false;
  let options: Parameters<typeof mount>[1] = { endpoint, controls, voiceDevice };
  try {
    if (link.renderer === 'host') {
      const [{ portalBridge }, { loadBundle }] = await Promise.all([
        import('./bridge'),
        import('./bundle'),
      ]);
      if (!live() || !root.value) return;
      const shadow = root.value.shadowRoot ?? root.value.attachShadow({ mode: 'open' });
      layer = shadow;
      load = await loadBundle(gateway, link, shadow, live);
      options = portalBridge(tab, controls, lifetime.signal);
    } else load = (await import('./mount')).mount;
    if (!live()) return;
    loaded = load(layer, options);
    const handle = await loaded;
    if (!live()) {
      handle.dispose();
      return;
    }
    tab.handle = handle;
    handle.setActive(endpoint.active.value);
    handle.available?.(endpoint.available.value);
  } catch {
    loaded = undefined;
    if (live()) failed.value = true;
  }
}
onMounted(attach);
onBeforeUnmount(() => {
  retired = true;
  lifetime.abort();
});
</script>
<template>
  <div ref="root" data-workspace-host class="h-full w-full" />
  <div v-if="failed" class="absolute inset-0 grid place-content-center gap-3 text-center">
    <p>无法加载此电脑的工作区，请确认两端已升级。</p>
    <button class="rounded-md p-2 underline" @click="attach">重新加载</button>
  </div>
</template>
