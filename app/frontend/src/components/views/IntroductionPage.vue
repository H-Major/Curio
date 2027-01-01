<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, type Component } from 'vue';
import { isMobileDevice } from '@/lib/workspaceLayout';
import IntroContent from '@/components/intro/shared/IntroContent.vue';

defineProps<{ portal?: boolean }>();

const viewport = isMobileDevice() ? window.matchMedia?.('(width < 640px)') : undefined;
const initialMobile = viewport?.matches ?? false;
const layout = shallowRef<Component>();
const failed = ref(false);

async function selectLayout() {
  const mobile = viewport?.matches ?? false;
  failed.value = false;
  try {
    const next = mobile
      ? await import('@/components/intro/MobileIntro.vue')
      : await import('@/components/intro/DesktopIntro.vue');
    // Keep the current page visible during a resize. Ignore a late result after rotating back.
    if (mobile === (viewport?.matches ?? false)) layout.value = next.default;
  } catch {
    if (mobile === (viewport?.matches ?? false)) failed.value = true;
  }
}

void selectLayout();
viewport?.addEventListener?.('change', selectLayout);
onBeforeUnmount(() => viewport?.removeEventListener?.('change', selectLayout));
</script>

<template>
  <IntroContent v-if="layout" :layout="layout" :portal="!!portal" :initial-mobile="initialMobile" />
  <button v-else-if="failed" @click="selectLayout">介绍页加载失败，重试</button>
</template>
