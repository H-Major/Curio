<script setup lang="ts">
import { onBeforeUnmount, ref, watchEffect } from 'vue';
import { ThrottledRenderController } from '@/engine/throttledRenderer';
import { useSettingsStore } from '@/stores';

const props = defineProps<{ answer: string; streaming: boolean }>();
const settings = useSettingsStore();
const html = ref('');
const renderer = new ThrottledRenderController({
  onRendered: (result) => {
    html.value = result.html;
  },
});
watchEffect(() =>
  renderer.schedule(props.answer, {
    streaming: props.streaming,
    theme: settings.resolvedTheme,
    markdownTheme: settings.localPrefs.markdownTheme,
  }),
);
onBeforeUnmount(() => renderer.dispose());
</script>

<template>
  <div class="curio-prose min-w-0 [overflow-wrap:anywhere]" v-html="html" />
</template>
