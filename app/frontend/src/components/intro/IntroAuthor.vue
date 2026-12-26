<script setup lang="ts">
import { ArrowUpRight, Github } from 'lucide-vue-next';
import { author, authorProfile } from '@/lib/projectLinks';
import avatar from './author.jpg';

defineProps<{ signature?: boolean }>();
</script>

<template>
  <address class="author" :class="{ signature }">
    <span v-if="signature" class="role" aria-hidden="true">开发者</span>
    <a
      :href="authorProfile"
      target="_blank"
      rel="noopener noreferrer"
      :aria-label="`${signature ? '开发者' : '作者'} ${author.name} 的 GitHub 主页 @${author.login}（新窗口打开）`"
    >
      <img :src="avatar" width="52" height="52" alt="" />
      <span class="name">{{ author.name }}</span>
      <span class="profile">
        <Github :size="16" aria-hidden="true" />@{{ author.login }}
        <ArrowUpRight :size="14" aria-hidden="true" />
      </span>
    </a>
    <p>
      南京航空航天大学<span class="separator"> · </span
      ><span class="college">计算机科学与技术学院</span>
    </p>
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
.role {
  position: absolute;
  top: 0;
  left: 0;
  padding: 0.25rem 0.75rem 0.25rem 0.875rem;
  border-top-left-radius: inherit;
  border-bottom-right-radius: 0.75rem;
  background: var(--brand-panel-border);
  color: var(--brand-hero-copy);
  font-size: 0.6875rem;
  line-height: 1.4;
  white-space: nowrap;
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
  position: relative;
  border-radius: 1.375rem;
  border: 1px solid var(--brand-device-border);
  background: var(--brand-author-surface);
  backdrop-filter: blur(12px);
}
@media (width >= 960px) {
  .signature {
    padding: 2.125rem 1.375rem 1.125rem;
    text-align: left;
    font-size: 0.8125rem;
    line-height: 1.65;
  }
  .signature a {
    display: grid;
    grid-template-columns: 52px 1fr;
    gap: 0 1rem;
    margin-bottom: 0.875rem;
  }
  .signature img {
    grid-row: span 2;
  }
  .signature .name {
    font-size: 1.25rem;
    line-height: 1.3;
  }
  .signature .profile {
    font-size: 0.875rem;
  }
  .signature .college {
    display: block;
  }
  .signature .separator {
    display: none;
  }
}
@media (width < 960px) {
  .signature {
    width: fit-content;
    max-width: 100%;
    margin: 1.125rem auto 0;
    padding: 1.875rem min(5vw, 1.375rem) 0.75rem;
    text-align: center;
    font-size: clamp(0.75rem, 3.3vw, 0.875rem);
  }
  .signature a {
    gap: 0.55rem;
    margin-bottom: 0.4rem;
  }
  .signature .name {
    font-size: 1rem;
  }
  .signature img {
    width: 32px;
    height: 32px;
  }
}
</style>
