<script setup lang="ts">
import { inject, onMounted, onBeforeUnmount, ref } from 'vue';
import { ArrowUp, ArrowUpRight, Github, Plus } from 'lucide-vue-next';
import apple from '@/components/intro/apple.svg';
import linux from '@/components/intro/linux.svg';
import windows from '@/components/intro/windows11.svg';
import AccessPreview from '@/components/intro/AccessPreview.vue';
import FeatureShowcase from '@/components/intro/FeatureShowcase.vue';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import HarnessShowcase from '@/components/intro/HarnessShowcase.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import DeploymentLink from '@/components/intro/DeploymentLink.vue';
import { workspacePath } from '@/router';
import { APP_VERSION } from '@/lib/appVersion';
import { repository } from '@/lib/projectLinks';
import { experienceKey } from '@/lib/experience';
const demo = inject(experienceKey, null);
const header = ref<HTMLElement>();
let observer: ResizeObserver | undefined;
onMounted(() => {
  if (!demo || !header.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(([entry]) =>
    header.value?.parentElement?.style.setProperty(
      '--intro-offset',
      entry.contentRect.height + 16 + 'px',
    ),
  );
  observer.observe(header.value);
});
onBeforeUnmount(() => observer?.disconnect());

const preview = ref<InstanceType<typeof WorkspacePreview>>();
const platforms = [
  { name: 'Linux / WSL2', icon: linux },
  { name: 'Windows', icon: windows },
  { name: 'macOS', icon: apple },
];
const capabilities = [
  {
    title: '分支对话与无缝切换',
    description: '选中回答里的文字就能开分支。换一款 Harness 追问，还能并排对照两份回答。',
  },
  {
    title: '隔离工作目录与版本化文件',
    description: '拖入文件或粘贴截图就能提问。生成的文件按回答版本保存，随时可下载。',
  },
];
const questions = [
  {
    title: '怎么开分支或中途切换 Harness？',
    answer: '选中文字后点「新建分支」。换一款 Harness 发送追问，Curio 会自动开分支。',
  },
  {
    title: 'Curio 怎样调用与管理 Harness？',
    answer: '管理员在「设置 → Harness 设置」里安装或连接本机程序。提问时，在输入框里选择要用的 Harness。',
  },
  {
    title: '开发项目的文件编辑器和终端怎么用？',
    answer: '管理员为项目选好工作目录后，打开右侧栏，点「文件系统」改代码，点「终端」运行命令。',
  },
  {
    title: '本地语音输入需要显卡吗？',
    answer: '不需要。管理员在「设置 → 输入」下载语音模型后，服务电脑就能用 CPU 转写。',
  },
  ...(demo
    ? [
        {
          title: '如何开始体验？',
          answer: '点右上角「进入体验区」，使用分享者开放的模型。',
        },
        {
          title: '体验内容会和谁共享？',
          answer: '所有体验者都能查看、编辑和删除共享工作区的草稿、附件和对话。',
        },
        {
          title: '如何换设备继续？',
          answer: '在新设备上打开同一条链接，点右上角「进入体验区」。',
        },
      ]
    : [
        {
          title: '在手机上还要重新配置吗？',
          answer: '不用。在手机浏览器打开同一站点，登录原账号即可。',
        },
        {
          title: '如何获得 Curio 账号？',
          answer: '自己部署时，用启动时显示的初始化码创建管理员账号。加入已有站点，用管理员提供的邀请码注册。',
        },
      ]),
];
</script>

<template>
  <div id="overview" class="overview">
    <header ref="header" class="sticky top-0 z-20 bg-[var(--brand-canvas)]/90 backdrop-blur-md">
      <div
        class="mx-auto flex min-h-17 max-w-400 flex-wrap items-center gap-x-2 px-2 min-[380px]:px-5 sm:px-9"
      >
        <a
          href="#overview"
          aria-label="Curio 首页"
          :aria-description="APP_VERSION"
          class="flex min-h-11 items-center gap-1.5 sm:gap-2"
        >
          <img
            src="/favicon.svg"
            alt=""
            width="32"
            height="32"
            class="size-6 shrink-0 min-[380px]:size-7 sm:size-8"
          />
          <span class="flex items-baseline gap-1 sm:gap-1.5">
            <BrandBadge prominent class="max-[360px]:text-xl" />
            <span
              v-if="APP_VERSION"
              class="text-[11px] text-zinc-400 tabular-nums min-[380px]:text-xs sm:text-[13px]"
            >
              {{ APP_VERSION }}
            </span>
          </span>
        </a>
        <nav
          class="absolute left-1/2 hidden -translate-x-1/2 gap-6 text-sm text-zinc-300 min-[1180px]:flex"
          aria-label="页内导航"
        >
          <a href="#overview">产品介绍</a>
          <a href="#preview">交互预览</a>
          <a href="#harnesses">Harness</a>
          <a href="#capabilities">核心能力</a>
          <a href="#access">多端访问</a>
          <a href="#deploy">多平台部署</a>
          <a href="#faq">常见问题</a>
        </nav>
        <div class="ml-auto flex items-center gap-2 max-[360px]:gap-1 sm:gap-5">
          <a
            :href="repository"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="GitHub 项目（新窗口打开）"
            class="inline-flex min-h-11 items-center gap-1 text-sm text-zinc-300 hover:text-white max-[360px]:text-xs sm:gap-2"
          >
            <Github :size="19" aria-hidden="true" />GitHub
          </a>
          <button
            v-if="demo"
            type="button"
            class="action account cursor-pointer disabled:opacity-60"
            :disabled="demo.busy"
            @click="demo.enter"
          >
            进入体验区
          </button>
          <a v-else :href="workspacePath" class="action account">
            登录 / 注册
            <ArrowUpRight :size="16" aria-hidden="true" class="hidden min-[420px]:block" />
          </a>
        </div>
      </div>
      <p
        v-if="demo?.message"
        role="alert"
        class="mx-auto max-w-4xl px-4 pb-3 text-center text-xs leading-5 text-amber-200"
      >
        {{ demo.message }}
      </p>
    </header>

    <main>
      <section class="hero px-4 text-center" aria-labelledby="intro-title">
        <h1 id="intro-title" class="font-semibold tracking-tight">
          <span class="inline-block">直接调用</span><span class="inline-block">主流 <span class="highlight">Harness</span></span>
        </h1>
        <p
          class="mx-auto mt-5 max-w-[26em] text-base leading-relaxed text-balance text-zinc-400 sm:max-w-none sm:text-lg"
        >
          随时开分支，换个 Harness 接着问。<br class="sm:hidden" />在浏览器里改代码、跑命令、语音提问。
        </p>
        <DeploymentLink class="action primary mt-7" />
        <p class="mt-3 text-sm leading-relaxed text-zinc-400">
          {{ demo ? '在自己的电脑上运行 Curio，无需邀请码。' : '本站凭邀请码注册。自行部署无需邀请码。' }}
        </p>
      </section>

      <WorkspacePreview ref="preview" />

      <section id="harnesses" class="reading" aria-labelledby="harnesses-title">
        <h2 id="harnesses-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          <span class="inline-block">一个工作区，</span
          ><span class="inline-block">四款 Harness</span>
        </h2>
        <p class="mt-4 text-zinc-300">
          {{ demo ? '选用分享者开放的模型。' : '用订阅、账号或 API Key 连接。' }}
          点 Harness 选模型，调节思考强度和回答篇幅。
        </p>
        <HarnessShowcase />
      </section>

      <section id="capabilities" class="capabilities-section" aria-labelledby="capabilities-title">
        <div class="reading mt-0">
          <h2 id="capabilities-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
            <span class="inline-block">不止聊天，</span><span class="inline-block">文件、终端与语音</span>
          </h2>
        </div>

        <FeatureShowcase @try-feature="preview?.openFeature($event)" />

        <div class="reading mt-14 sm:mt-16">
          <ul class="grid gap-x-8 sm:grid-cols-2">
            <li
              v-for="item in capabilities"
              :key="item.title"
              class="border-t border-white/15 py-6"
            >
              <h3 class="mb-2.5 text-lg font-semibold text-white">{{ item.title }}</h3>
              <p class="text-sm text-zinc-300">{{ item.description }}</p>
            </li>
          </ul>
        </div>
      </section>

      <section id="access" class="reading" aria-labelledby="access-title">
        <h2 id="access-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          多端访问
        </h2>
        <p class="mt-6 text-zinc-300">
          电脑上并排看原文和分支，手机上接着问。
          {{ demo ? '打开同一条体验链接即可继续。' : '登录同一账号，对话自动同步。' }}
        </p>
        <AccessPreview @select="preview?.openAccessExample($event)" />
      </section>

      <section id="deploy" class="reading" aria-labelledby="deploy-title">
        <h2 id="deploy-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          多平台部署
        </h2>
        <p class="mt-6 text-zinc-300">
          在一台电脑上部署 Curio，其他设备用浏览器访问。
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
          Linux / WSL2（x86_64）已验证，Windows 原生版和 macOS 适配中。
        </p>
        <DeploymentLink class="mt-6 inline-flex items-center gap-2 font-medium hover:underline">
          前往 GitHub 查看部署指南
        </DeploymentLink>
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

    <footer class="reading flex flex-wrap items-center justify-between gap-2 pb-12 text-sm">
      <DeploymentLink class="action primary">GitHub 部署指南</DeploymentLink>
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
  background: var(--brand-canvas);
  padding-bottom: env(safe-area-inset-bottom);
}
.overview[style] :deep(section[id]) {
  scroll-margin-top: var(--intro-offset, 6rem);
}
.hero {
  padding-block: clamp(3rem, 7vh, 6rem) clamp(3rem, 7vh, 5rem);
}
h1 {
  font-size: clamp(2.2rem, 5vw, 4.25rem);
  line-height: 1.16;
}
.highlight {
  background: var(--brand-highlight);
  background-clip: text;
  color: transparent;
}
.reading {
  width: min(700px, 88%);
  margin: clamp(5rem, 9vw, 8rem) auto 0;
  line-height: 1.8;
  scroll-margin-top: 6rem;
}
.capabilities-section {
  margin-top: clamp(5rem, 9vw, 8rem);
  scroll-margin-top: 6rem;
}
.capabilities-section > .reading:first-child {
  margin-top: 0;
}
.capabilities-section > .reading:last-child {
  margin-top: clamp(3.5rem, 6vw, 5rem);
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
.account {
  flex-shrink: 0;
  border: 1px solid rgb(255 255 255 / 15%);
  background: rgb(255 255 255 / 6%);
  white-space: nowrap;
}
.account:hover {
  background: rgb(255 255 255 / 12%);
}
.hero .primary {
  min-height: 3.25rem;
  padding-inline: 1.75rem;
  font-size: 1rem;
}
.primary {
  min-height: 2.875rem;
  font-weight: 600;
  padding: 0 1.25rem;
  background: white;
  color: var(--brand-action-text);
}
.primary:hover {
  background: var(--brand-action-hover);
}
nav a:hover {
  color: white;
}
summary::-webkit-details-marker {
  display: none;
}
@media (max-width: 419px) {
  footer .primary {
    padding-inline: 0.625rem;
    gap: 0.25rem;
    font-size: 0.8125rem;
  }
  header .action {
    padding-inline: 0.5rem;
  }
}
@media (max-width: 360px) {
  header .action {
    font-size: 0.75rem;
  }
  .hero p {
    font-size: 0.875rem;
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
