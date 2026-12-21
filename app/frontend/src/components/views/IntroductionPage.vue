<script setup lang="ts">
import { ref } from 'vue';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpRight,
  Github,
  GitBranch,
  MessageSquare,
  Plus,
} from 'lucide-vue-next';
import apple from '@/components/intro/apple.svg';
import linux from '@/components/intro/linux.svg';
import windows from '@/components/intro/windows11.svg';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import { harnesses } from '@/components/intro/harnesses';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import { workspacePath } from '@/router';

const preview = ref<InstanceType<typeof WorkspacePreview>>();
const repository = 'https://github.com/H-Major/Curio';
const platforms = [
  { name: 'Linux / WSL2', icon: linux },
  { name: 'Windows', icon: windows },
  { name: 'macOS', icon: apple },
];
const questions = [
  {
    title: '怎么从回答里开分支？',
    answer:
      '选中回答里感兴趣的一段，点击「新建分支」，也可以右键整条回答开分支。每条思路都能独立追问。点击对话路径可以回到原文，在电脑上还能并排对照上下级对话。',
  },
  {
    title: 'Curio 怎样调用 Harness？',
    answer:
      '你在浏览器里提问，Curio 在服务电脑上启动所选的 Harness，把回答实时显示在当前对话里。管理员可以在「设置 → Harness 设置」中安装程序，也可以选择这台电脑上已有的程序。',
  },
  {
    title: '在手机上还要重新配置吗？',
    answer:
      '不用。管理员开通公网 HTTPS 访问后，在手机浏览器里打开同一站点，登录同一个 Curio 账号，就能继续对话，使用已有的连接。运行 Harness 的服务电脑需要保持在线。',
  },
  {
    title: '如何获得 Curio 账号？',
    answer:
      '自己部署时，首次在服务电脑上点击「登录 / 注册」，用启动时显示的初始化码创建管理员账号。加入已有站点时，请向管理员索取邀请码，在登录页选择注册。',
  },
];
</script>

<template>
  <div id="overview" class="overview">
    <header class="sticky top-0 z-20 bg-[#09090b]/90 backdrop-blur-md">
      <div
        class="mx-auto flex h-17 max-w-400 items-center justify-between px-3 min-[380px]:px-5 sm:px-9"
      >
        <a href="#overview" aria-label="Curio 首页"
          ><BrandBadge prominent class="[&>img]:grayscale"
        /></a>
        <nav
          class="absolute left-1/2 hidden -translate-x-1/2 gap-7 text-sm text-zinc-300 min-[1100px]:flex"
          aria-label="页内导航"
        >
          <a href="#overview">产品介绍</a>
          <a href="#preview">交互预览</a>
          <a href="#access">多端访问</a>
          <a href="#harnesses">Harness</a>
          <a href="#deploy">多平台部署</a>
          <a href="#faq">常见问题</a>
        </nav>
        <div class="flex items-center gap-1 sm:gap-5">
          <a
            :href="repository"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="GitHub 项目（新窗口打开）"
            class="inline-flex min-h-11 min-w-10 items-center justify-center gap-2 text-sm text-zinc-300 hover:text-white"
          >
            <Github :size="19" aria-hidden="true" /><span class="hidden lg:inline">GitHub</span>
          </a>
          <a
            :href="workspacePath"
            class="action shrink-0 whitespace-nowrap border border-white/15 bg-white/6 hover:bg-white/12"
          >
            登录 / 注册 <ArrowUpRight :size="16" aria-hidden="true" />
          </a>
        </div>
      </div>
    </header>

    <main>
      <section class="hero px-4 text-center" aria-labelledby="intro-title">
        <h1 id="intro-title" class="font-semibold tracking-tight">
          直接调用 <span class="inline-block">4 款主流 <span class="highlight">Harness</span></span>
        </h1>
        <p
          class="mx-auto mt-5 max-w-[24em] text-base leading-relaxed text-balance text-zinc-400 sm:max-w-none sm:text-lg"
        >
          多平台部署、多端访问。<br class="sm:hidden" />随时从回答开分支，保留原对话。
        </p>
        <div class="mt-7 flex items-center justify-center gap-6">
          <a :href="workspacePath" class="action primary">
            开始使用 Curio <ArrowUpRight :size="17" aria-hidden="true" />
          </a>
          <a
            href="#preview"
            class="inline-flex items-center gap-1 py-3 text-sm font-medium text-zinc-300 hover:text-white"
          >
            体验预览 <ArrowDown :size="16" aria-hidden="true" />
          </a>
        </div>
      </section>

      <WorkspacePreview ref="preview" />

      <section id="access" class="reading" aria-labelledby="access-title">
        <h2 id="access-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          多端访问
        </h2>
        <p class="mt-6 text-zinc-300">
          在电脑上并排查看原文和分支，换到手机上接着追问。开通公网 HTTPS
          访问后，用浏览器登录同一账号，就能继续之前的对话。
        </p>
        <div class="screens mt-9">
          <a href="#preview" @click="preview?.selectDevice(false)">
            <div class="desktop">
              <div class="window-bar" aria-hidden="true"></div>
              <div class="panes">
                <div class="thread">
                  <strong><MessageSquare :size="20" />原对话</strong>
                  <p class="question">搜索请求太频繁，怎么办？</p>
                  <p>等用户停止输入 300 毫秒后，再发起搜索。</p>
                </div>
                <div class="thread">
                  <strong><GitBranch :size="20" />分支</strong>
                  <p class="question">旧请求更晚返回呢？</p>
                  <p>只显示最新请求的结果，取消之前的请求。</p>
                </div>
              </div>
            </div>
            <span>体验电脑端 <ArrowUpRight :size="16" /></span>
          </a>
          <a href="#preview" @click="preview?.selectDevice(true)">
            <div class="phone thread">
              <strong><GitBranch :size="20" />分支</strong>
              <p>只显示最新请求的结果，取消之前的请求。</p>
              <p class="question">怎么取消？</p>
              <p>用 AbortController 中止上一次请求。</p>
            </div>
            <span>体验手机端 <ArrowUpRight :size="16" /></span>
          </a>
        </div>
      </section>

      <section id="harnesses" class="reading" aria-labelledby="harnesses-title">
        <h2 id="harnesses-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          <span class="inline-block">一个工作区，</span
          ><span class="inline-block">四款 Harness</span>
        </h2>
        <p class="mt-6 text-zinc-300">
          用自己的订阅、账号或 API Key 连接。新建会话或开分支时，就能选择要调用的 Harness。
        </p>
        <ul class="mt-8 grid gap-x-8 sm:grid-cols-2">
          <li v-for="item in harnesses" :key="item.icon_key" class="border-t border-white/15 py-6">
            <h3 class="mb-3 flex items-center gap-3 text-xl font-semibold">
              <HarnessIcon :harness="item.icon_key" :size="32" />
              {{ item.display_name }}
            </h3>
            <p class="text-sm text-zinc-300">{{ item.connection }}</p>
          </li>
        </ul>
      </section>

      <section id="deploy" class="reading" aria-labelledby="deploy-title">
        <h2 id="deploy-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          多平台部署
        </h2>
        <p class="mt-6 text-zinc-300">
          选择一台常用的电脑部署 Curio。Harness 只需在这台电脑上安装一次，其他设备无需重复安装。
        </p>
        <ul
          class="mt-7 flex justify-between border-y border-white/15 py-6 sm:justify-start sm:gap-12"
        >
          <li
            v-for="platform in platforms"
            :key="platform.name"
            class="flex flex-col items-center gap-3 text-sm sm:flex-row sm:text-lg"
          >
            <img :src="platform.icon" alt="" width="28" height="28" class="invert" />
            {{ platform.name }}
          </li>
        </ul>
        <p class="mt-4 text-sm text-zinc-400">
          实际调用 Harness 需要 x86_64 Linux 或 WSL2。Windows 原生和 macOS 可使用模拟模式。
        </p>
        <a
          :href="repository"
          target="_blank"
          rel="noopener noreferrer"
          class="mt-6 inline-flex items-center gap-2 font-medium hover:underline"
        >
          <Github :size="19" aria-hidden="true" />前往 GitHub 查看部署指南
          <ArrowUpRight :size="17" aria-hidden="true" />
        </a>
      </section>

      <section id="faq" class="reading" aria-labelledby="faq-title">
        <h2 id="faq-title" class="mb-7 text-3xl font-semibold tracking-tight sm:text-4xl">
          常见问题
        </h2>
        <details
          v-for="item in questions"
          :key="item.title"
          class="group border-b border-white/12 first-of-type:border-t"
        >
          <summary class="flex cursor-pointer items-center justify-between gap-6 py-5 font-medium">
            {{ item.title }}
            <Plus
              class="shrink-0 text-zinc-400 group-open:rotate-45"
              :size="20"
              aria-hidden="true"
            />
          </summary>
          <p class="pb-6 text-zinc-400">{{ item.answer }}</p>
        </details>
      </section>
    </main>

    <footer class="reading flex items-center justify-between pb-12 text-sm">
      <a :href="workspacePath" class="action primary">
        开始使用 Curio <ArrowUpRight :size="17" aria-hidden="true" />
      </a>
      <a
        href="#overview"
        class="inline-flex items-center gap-1 py-3 text-zinc-300 hover:text-white"
      >
        回到顶部 <ArrowUp :size="16" aria-hidden="true" />
      </a>
    </footer>
  </div>
</template>

<style scoped>
.overview {
  background: #09090b;
  padding-bottom: env(safe-area-inset-bottom);
}
.hero {
  padding-block: clamp(3rem, 7vh, 6rem) clamp(3rem, 7vh, 5rem);
}
h1 {
  font-size: clamp(2.2rem, 5vw, 4.25rem);
  line-height: 1.16;
}
.highlight {
  background: linear-gradient(110deg, #b8f1ff, #92b5ff 50%, #c2a1ff);
  background-clip: text;
  color: transparent;
}
.reading {
  width: min(700px, 88%);
  margin: clamp(5rem, 9vw, 8rem) auto 0;
  line-height: 1.8;
  scroll-margin-top: 6rem;
}
.screens {
  display: grid;
  grid-template-columns: 1fr 218px;
  align-items: end;
  gap: 4%;
  width: min(960px, 88vw);
  position: relative;
  left: 50%;
  transform: translateX(-50%);
}
.screens a {
  display: grid;
  justify-items: center;
  gap: 1rem;
  color: #d4d4d8;
}
.desktop,
.phone {
  color: white;
  background: var(--bg-canvas);
  box-shadow: 0 10px 32px #0007;
  width: 100%;
}
.desktop {
  border: 1px solid #ffffff30;
  border-radius: 20px;
  overflow: hidden;
}
.window-bar {
  height: 44px;
  display: flex;
  align-items: center;
  padding-left: 24px;
  background: var(--bg-sidebar);
}
.window-bar::before {
  content: '';
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #666;
  box-shadow:
    17px 0 #666,
    34px 0 #666;
}
.panes {
  display: grid;
  grid-template-columns: 1fr 1fr;
  min-height: 360px;
}
.thread {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
  padding: clamp(1rem, 2vw, 2rem);
  font-size: clamp(18px, 1.7vw, 22px);
  line-height: 1.55;
}
.panes .thread + .thread {
  border-left: 1px solid var(--border-default);
}
.thread strong {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 500;
  color: #b4d9ff;
}
.question {
  align-self: end;
  padding: 10px 16px;
  border-radius: 20px;
  background: #383838;
}
.phone {
  width: 218px;
  min-height: 456px;
  border: 5px solid #050505;
  outline: 2px solid #777;
  border-radius: 36px;
  padding: 12px 16px;
  font-size: 18px;
  gap: 1rem;
}
.phone::before,
.phone::after {
  content: '';
  margin-inline: auto;
  width: 68px;
  height: 19px;
  border-radius: 99px;
  background: black;
}
.phone::after {
  margin-top: auto;
  height: 3px;
  background: white;
}
.screens span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 1rem;
}
.screens a:hover span {
  color: white;
  text-decoration: underline;
}
@media (max-width: 850px) {
  .screens {
    grid-template-columns: 1fr;
    gap: 2rem;
  }
  .panes {
    min-height: 0;
  }
}
@media (max-width: 540px) {
  .panes {
    grid-template-columns: 1fr;
  }
  .panes .thread + .thread {
    border-left: 0;
    border-top: 1px solid var(--border-default);
  }
  .thread {
    gap: 1rem;
  }
}
.action {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0 1rem;
  min-height: 2.625rem;
  border-radius: 999px;
  font-size: 0.875rem;
  font-weight: 500;
  transition: background-color 150ms;
}
.primary {
  min-height: 2.875rem;
  padding: 0 1.25rem;
  background: white;
  color: #111;
}
.primary:hover {
  background: #e4e4e7;
}
nav a:hover {
  color: white;
}
summary::-webkit-details-marker {
  display: none;
}
@media (max-width: 379px) {
  header .action {
    padding-inline: 0.625rem;
  }
}
@media (max-width: 600px) {
  #harnesses-title {
    font-size: min(6.5vw, 1.875rem);
  }
  .reading h2 {
    font-size: min(7.5vw, 1.875rem);
    text-wrap: balance;
  }
  h1 {
    font-size: clamp(2rem, 9.8vw, 3.1rem);
    text-wrap: balance;
  }
}
</style>
