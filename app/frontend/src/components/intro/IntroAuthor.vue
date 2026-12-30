<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { useIntroEnglish } from './language';

import { ArrowUpRight, Github } from 'lucide-vue-next';
import { author, authorProfile } from '@/lib/projectLinks';
import avatar from './author.jpg';

const tr = useDisplayText();
const english = useIntroEnglish();

defineProps<{ signature?: boolean }>();
</script>

<template>
  <address class="author" :class="{ signature }">
    <a
      :href="authorProfile"
      target="_blank"
      rel="noopener noreferrer"
      :aria-label="english ? `${signature ? 'Developer' : 'Author'} ${author.name} on GitHub @${author.login} (opens in a new window)` : `${signature ? '开发者' : '作者'} ${author.name} 的 GitHub 主页 @${author.login}（新窗口打开）`"
    >
      <span v-if="signature" class="role" aria-hidden="true">{{ tr('开发者') }}</span>
      <img :src="avatar" width="52" height="52" alt="" />
      <span class="name">{{ author.name }}</span>
      <span class="profile">
        <Github :size="16" aria-hidden="true" />@{{ author.login }}
        <ArrowUpRight :size="14" aria-hidden="true" />
      </span>
    </a>
    <p>{{ tr('南京航空航天大学 · 计算机科学与技术学院') }}</p>
  </address>
</template>

<style scoped>
.author {
  color: var(--brand-hero-copy);
  font-size: clamp(0.8125rem, 3.7vw, 0.9375rem);
  font-style: normal;
}
a,
.profile {
  display: inline-flex;
  align-items: center;
}
a {
  gap: 0.75rem;
  margin-bottom: 0.875rem;
  color: white;
}
.name {
  font-size: 1.125rem;
  font-weight: 500;
}
.profile {
  gap: 0.375rem;
  color: var(--brand-link);
  transition: color 0.18s;
}
img {
  border-radius: 50%;
  box-shadow: 0 0 0 3px var(--brand-panel-border);
}
a:hover .profile {
  color: white;
}
.signature {
  width: fit-content;
  max-width: 100%;
  padding: 1rem;
  border-radius: 1.25rem;
  border: 1px solid var(--brand-panel-border);
  background: var(--brand-author-surface);
  backdrop-filter: blur(12px);
  text-align: left;
  font-size: 0.8125rem;
  line-height: 1.6;
}
.signature a {
  display: grid;
  grid-template-columns: auto 1fr auto;
  grid-template-areas:
    'portrait name role'
    'portrait profile profile';
  gap: 0.25rem 0.75rem;
  margin-bottom: 0.75rem;
}
.role {
  grid-area: role;
  place-self: start end;
  padding: 0.125rem 0.375rem;
  border-radius: 0.375rem;
  background: var(--brand-panel-border);
  color: var(--brand-hero-copy);
  font-size: 0.6875rem;
  line-height: 1.4;
  white-space: nowrap;
}
.signature img {
  grid-area: portrait;
}
.signature .name {
  grid-area: name;
  font-size: 1.5rem;
  font-weight: 600;
  line-height: 1.2;
  letter-spacing: -0.025em;
}
.signature .profile {
  grid-area: profile;
  font-size: 0.8125rem;
}
.signature .profile svg {
  width: 14px;
}
.signature p {
  padding-top: 0.625rem;
  border-top: 1px solid var(--brand-panel-border);
}
.author:lang(en) {
  container-type: inline-size;
}
.author.signature:lang(en) {
  width: 22rem;
}
.author:lang(en) p {
  white-space: pre-line;
  text-align: center;
  font-family: Arial, sans-serif;
  font-size: clamp(0.6875rem, 4.35cqi, 0.875rem);
  line-height: 1.6;
}
@media (width >= 960px) {
  .signature p {
    font-size: clamp(0.75rem, 1.2vw, 0.8125rem);
    white-space: nowrap;
  }
}
@media (width < 960px) {
  .signature {
    margin: 1.125rem auto 0;
    padding: 0.75rem 1rem;
  }
  .signature a {
    column-gap: 0.625rem;
  }
  .signature .name {
    font-size: 1.1875rem;
  }
  .signature img {
    width: 44px;
    height: 44px;
  }
  .signature p {
    padding-top: 0.5rem;
  }
}
</style>
