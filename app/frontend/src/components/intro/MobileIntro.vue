<script setup lang="ts">
import MobileModelDemo from './MobileModelDemo.vue';
import { useDisplayText } from '@/lib/displayText';

const tr = useDisplayText();
</script>

<template>
  <main>
    <slot name="hero" :actions-first="false" />
    <div class="reading intro-questions">
      <ul>
        <li>{{ tr('同时用几款 Harness，窗口切不过来了？') }}</li>
        <li>{{ tr('好几台电脑在跑任务，进度得挨个查？') }}</li>
        <li>{{ tr('多个 Agent 一起干活，还得你来回传话？') }}</li>
      </ul>
      <p class="intro-invitation">{{ tr('来试试 Curio！') }}</p>
    </div>
    <slot name="highlights" />
    <slot name="harnesses" :model-demo="MobileModelDemo" :phone="true" />
    <slot name="preview" :controls-above="false" />
    <slot name="download" />
    <slot name="models" />
    <slot name="faq" />
  </main>
</template>

<style scoped>
@font-face {
  font-family: 'Curio Questions';
  src: url('@/assets/fonts/intro-questions.woff2') format('woff2');
  font-display: swap;
}
@font-face {
  font-family: 'Curio Invitation';
  src: url('@/assets/fonts/intro-invitation.woff2') format('woff2');
  font-weight: 500;
  font-display: swap;
}
.intro-questions {
  width: min(740px, 90%);
  margin: 0 auto;
  line-height: 1.75;
  font-size: clamp(1.0625rem, 4.4vw, 1.4375rem);
  text-align: center;
  text-wrap: balance;
}
.intro-questions ul {
  display: grid;
  gap: 0.375rem;
  color: #dce4f4;
  font-family: 'Curio Questions', 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif;
}
.intro-invitation {
  margin-top: 0.75rem;
  color: color-mix(in srgb, var(--brand-hero-copy) 63%, white);
  font-family: 'Curio Invitation', 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif;
  font-weight: 500;
}
.intro-questions + :deep(.highlight) {
  margin-top: calc(var(--section-gap) / 2);
}
main > :deep(#preview) {
  margin-top: var(--section-gap);
}
@media (width < 640px) {
  main :deep(.download-recommendation-short) {
    display: inline;
  }
  main :deep(.download-recommendation-full) {
    display: none;
  }
  main :deep(.download-recommendation) {
    position: absolute;
    top: 0;
    left: 50%;
    translate: -50% -50%;
    background: var(--brand-toolbar);
  }
  main :deep(.hero) {
    --signature-gap: 1.5rem;
    padding-block: clamp(1rem, 3.4svh, 2rem) var(--signature-gap);
  }
  main :deep(.intro-copy) {
    font-size: clamp(0.8125rem, 3.7vw, 1rem);
  }
  main :deep(.intro-copy:lang(en)) {
    font-size: clamp(0.75rem, 3.65vw, 1rem);
  }
  main :deep(.deploy-hint) {
    font-size: 0.75rem;
  }
  main :deep(.hero .signature) {
    margin-top: var(--signature-gap);
    padding-inline: 1.375rem;
  }
  main :deep(.hero .signature:lang(en)) {
    width: fit-content;
    container-type: normal;
  }
  main :deep(.hero .signature > a) {
    column-gap: 0.875rem;
    margin-bottom: 0;
  }
  main :deep(.hero .signature > p) {
    display: none;
  }
  main :deep(.subtitle) {
    font-size: 0.9375rem;
  }
  main :deep(#agents figure) {
    margin-top: calc(var(--figure-gap) / 2 - 40px);
  }
}
@media (width < 380px) {
  main :deep(.portal-actions svg) {
    width: 15px;
    height: 15px;
  }
  main :deep(.hero) {
    padding-inline: 0.375rem;
  }
  main :deep(.hero h1) {
    font-size: min(6.75vw, 1.4375rem);
  }
}
@media (height < 760px) {
  main :deep(.hero) {
    padding-block-start: 1.5rem;
  }
}
</style>
