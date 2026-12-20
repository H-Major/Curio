<script setup lang="ts">
import { useAuthStore } from '@/stores/auth';

const auth = useAuthStore();
void auth.check();
</script>

<template>
  <main class="identity-shell">
    <img width="48" height="48" src="/favicon.svg" alt="" />
    <h1 class="text-xl font-semibold">CurioTree</h1>
    <p v-if="auth.failed" role="alert">暂时无法确认登录状态，请稍后重试。</p>
    <p v-else-if="!auth.view" role="status">正在确认登录状态…</p>
    <p v-else-if="auth.view.state === 'authenticated'" role="status">工作区正在准备中。</p>
    <p v-else-if="auth.view.setup_required" role="status">请在服务电脑完成初始化。</p>
    <p v-else role="status">请登录后继续。</p>
    <button
      v-if="auth.failed || auth.view"
      type="button"
      class="rounded-lg bg-[var(--accent-primary)] px-5 py-3 text-[var(--accent-primary-foreground)]"
      @click="auth.check()"
    >
      重试
    </button>
  </main>
</template>
