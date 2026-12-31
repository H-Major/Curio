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
  --divider-width: 7.8em;
  position: relative;
  width: min(740px, 90%);
  margin: 0 auto;
  line-height: 1.75;
  font-size: clamp(1.0625rem, 4.4vw, 1.4375rem);
  text-align: center;
  text-wrap: balance;
}
.intro-questions:lang(en) {
  --divider-width: clamp(14.25rem, 69vw, 19rem);
}
.intro-questions::after {
  content: '';
  position: absolute;
  inset-block-start: calc(100% + var(--section-gap) / 2);
  inset-inline: 0;
  width: min(calc(var(--divider-width) * 1.66), 100%);
  height: 5px;
  margin-inline: auto;
  translate: 0 -50%;
  background: linear-gradient(90deg, transparent, var(--brand-link) 23%, #cccbff 70%, transparent);
  opacity: 0.62;
  clip-path: polygon(
    0 73%,
    7% 57%,
    16% 43%,
    26% 35%,
    37% 38%,
    46% 26%,
    55% 17%,
    66% 23%,
    77% 33%,
    88% 44%,
    100% 55%,
    88% 64%,
    77% 63%,
    66% 58%,
    55% 68%,
    46% 79%,
    37% 72%,
    26% 66%,
    16% 69%,
    7% 73%
  );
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
    padding-block: clamp(1rem, 3.4svh, 2rem) 1rem;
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
