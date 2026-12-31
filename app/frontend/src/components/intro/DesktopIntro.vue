<script setup lang="ts">
import DesktopModelDemo from './DesktopModelDemo.vue';
</script>

<template>
  <main>
    <slot name="hero" :actions-first="true" />
    <slot name="preview" :controls-above="true" />
    <slot name="highlights" />
    <slot name="harnesses" :model-demo="DesktopModelDemo" :phone="false" />
    <slot name="download" />
    <slot name="models" />
    <slot name="faq" />
  </main>
</template>

<style scoped>
main :deep(.title-group + .portal-actions) {
  margin-top: 1.75rem;
}
main :deep(.portal-actions + .intro-copy) {
  margin-bottom: 0;
}
@media (width >= 960px) {
  main:lang(en) :deep(.hero) {
    --hero-tagline-size: clamp(1.625rem, calc((100vw - 46rem) / 12), min(3vw, 2.625rem));
  }
  main:lang(en) :deep(.title-group) {
    max-width: max(20rem, calc(100vw - 46rem));
  }
  main:lang(en) :deep(.title-group + .intro-copy) {
    margin-top: 4.5rem;
  }
  main :deep(.hero) {
    padding-inline: 0;
  }
  main :deep(.headline) {
    position: relative;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    place-items: center;
    width: 100%;
  }
  main :deep(.title-group) {
    grid-column: 2;
  }
  main :deep(.headline > :not(.title-group, .signature)) {
    grid-column: 1 / -1;
  }
  main :deep(.headline > .signature) {
    position: absolute;
    grid-area: 1 / 3 / 2 / 4;
    inset-inline: 0;
    bottom: calc(var(--hero-tagline-size) * 0.65);
    margin-inline: auto;
    max-width: calc(100% - 1rem);
    transform: translateY(50%);
  }
}
@media (960px <= width < 1200px) {
  main:lang(en) :deep(.headline > .signature) {
    bottom: 0;
    transform: none;
  }
}
@media (width >= 640px) {
  main :deep(#harnesses figure) {
    max-width: 640px;
    padding-block: 1.5rem;
  }
}
</style>
