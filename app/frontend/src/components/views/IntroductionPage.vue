<script setup lang="ts">
import { inject, onMounted, onBeforeUnmount, ref } from 'vue';
import { ArrowDown, ArrowUp, ArrowUpRight, Github, Plus } from 'lucide-vue-next';
import apple from '@/components/intro/apple.svg';
import linux from '@/components/intro/linux.svg';
import windows from '@/components/intro/windows11.svg';
import AccessPreview from '@/components/intro/AccessPreview.vue';
import FeatureShowcase from '@/components/intro/FeatureShowcase.vue';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import { harnesses } from '@/components/intro/harnesses';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import IntroAction from '@/components/intro/IntroAction.vue';
import { APP_VERSION } from '@/lib/appVersion';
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
const repository = 'https://github.com/H-Major/Curio';
const platforms = [
  { name: 'Linux / WSL2', icon: linux },
  { name: 'Windows', icon: windows },
  { name: 'macOS', icon: apple },
];
const capabilities = [
  {
    title: '分支对话与无缝切换',
    description:
      '划词或右键任意回答开分支，电脑端双栏对照、全景图与平铺／树形排列随时切换。续问时改选其他 Harness 会自动派生分支，分隔线以上保持连续阅读；支持的程序还可从所选回答原生 Fork 会话。',
  },
  {
    title: '隔离工作目录与版本化文件',
    description:
      '支持拖拽、多选和粘贴截图上传资料，独立聊天、普通项目与开发项目都在隔离工作目录中处理文件。AI 生成的文件随回答版本保存，随时从回答卡片或右侧「资料」栏按需下载，旧版本互不覆盖。',
  },
  {
    title: 'Git 工作树与差异查看',
    description:
      '绑定部署机工作目录后，右侧栏 Git 面板集中展示当前分支、上游领先／落后数与分组变更（冲突、暂存、修改、未跟踪），支持逐文件差异、创建和切换工作树及查看提交历史。',
  },
  {
    title: '多人共享与体验模式',
    description:
      '管理员可用邀请码开放多人独立隔离使用，各账号拥有独立连接与工作区；开启自动沙箱后也可启用体验模式，分享免注册试玩链接。',
  },
];
const questions = [
  {
    title: '怎么开分支或中途切换 Harness？',
    answer:
      '选中回答里的文字点击「新建分支」，或右键整条回答开分支；在已有对话续问时，直接改选另一款 Harness 发送，Curio 会自动从上一轮创建分支并在分隔线以上保留连续阅读。点击路径可回看原文，电脑端支持双栏对照、全景图以及平铺／树形会话排列切换。',
  },
  {
    title: 'Curio 怎样调用与管理 Harness？',
    answer:
      '你在浏览器里提问，Curio 在服务电脑上启动所选的 Harness 并实时流式返回。管理员可在「设置 → Harness 设置」中一键安装或选用本机程序，安装时自动在隔离环境中检测兼容性。每个项目都会记住最近使用的工具、模型和思考强度，工具权限默认自动审批，也可在「设置 → 模型与搜索」改为手动逐项确认。',
  },
  {
    title: '开发项目的文件编辑器和终端怎么用？',
    answer:
      '所有聊天都支持隔离工作目录，AI 生成的文件按回答版本保存，可从回答或右侧「资料」栏按需下载。正式管理员还可以为部署机开发项目绑定 Linux 或 WSL2 工作目录：右侧栏「文件系统」提供 Git 状态着色、可调宽文件树、Ctrl/⌘ + S 保存与并发冲突保护，桌面端支持全宽展开，手机端自动软换行；「终端」支持多终端切换、手机快捷按键与断开不中断的后台命令。',
  },
  {
    title: '本地语音输入需要显卡吗？',
    answer:
      '不需要。管理员在「设置 → 输入」下载一次约 242 MB 的模型（支持断点续传与备用源校验）后，服务电脑即可用 CPU 本地转写，原始录音不写入数据库、附件或日志。支持点按或长按 350 ms 说话、上滑取消、边说边分段预览，最长 120 秒；结束后插入原光标处且不自动发送，采集受阻时自动回退原生录音，是否显示麦克风可按账号开关。',
  },
  ...(demo
    ? [
        {
          title: '如何开始体验？',
          answer: '点击「立即体验」即可使用分享者开放的模型，无需注册或配置连接。',
        },
        {
          title: '体验内容会和谁共享？',
          answer:
            '所有体验者都能看到已保存的草稿、待发附件和对话，可以继续编辑、发送或删除。请勿提交敏感资料。',
        },
        {
          title: '如何换设备继续？',
          answer: '在另一台设备上打开同一条体验链接，点击「立即体验」即可继续。',
        },
      ]
    : [
        {
          title: '在手机上还要重新配置吗？',
          answer:
            '不用。管理员开通公网 HTTPS 访问后，在手机浏览器里打开同一站点，登录同一个 Curio 账号，就能继续对话、使用已有连接、语音输入以及右侧栏文件和开发工具。运行 Harness 的服务电脑需要保持在线。',
        },
        {
          title: '如何获得 Curio 账号？',
          answer:
            '自己部署时，首次在服务电脑上点击「登录 / 注册」，用启动时显示的初始化码创建管理员账号。加入已有站点时，请向管理员索取邀请码注册；管理员也可在开启自动沙箱后打开「体验模式」，分享免注册体验链接。',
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
          <a href="#access">多端访问</a>
          <a href="#harnesses">Harness</a>
          <a href="#capabilities">核心能力</a>
          <a href="#deploy">多平台部署</a>
          <a href="#faq">常见问题</a>
        </nav>
        <div class="ml-auto flex items-center gap-2 sm:gap-5">
          <a
            :href="repository"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="GitHub 项目（新窗口打开）"
            class="inline-flex min-h-11 items-center gap-1 text-sm text-zinc-300 hover:text-white sm:gap-2"
          >
            <Github :size="19" aria-hidden="true" />GitHub
          </a>
          <IntroAction
            label="登录 / 注册"
            class="action shrink-0 whitespace-nowrap border border-white/15 bg-white/6 hover:bg-white/12"
          >
            <ArrowUpRight :size="16" aria-hidden="true" class="hidden min-[420px]:block" />
          </IntroAction>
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
          直接调用<span class="inline-block">主流 <span class="highlight">Harness</span></span>
        </h1>
        <p
          class="mx-auto mt-5 max-w-[26em] text-base leading-relaxed text-balance text-zinc-400 sm:max-w-none sm:text-lg"
        >
          多平台部署、多端访问。<br class="sm:hidden" />随时从回答开分支或切换 Harness，内置文件编辑、终端与本地语音输入。
        </p>
        <div class="mt-7 flex items-center justify-center gap-6">
          <IntroAction label="开始使用 Curio" class="action primary">
            <ArrowUpRight :size="17" aria-hidden="true" />
          </IntroAction>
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
          在电脑上选中「300 毫秒」开分支，比较两种等待时间。换到手机，接着问按下回车能不能立即搜索，或直接按住麦克风语音追问、拉开右侧栏查看文件与 Git 差异。
          {{
            demo
              ? '在两台设备上打开同一条体验链接即可继续对话。'
              : '开通公网 HTTPS 访问后，在两台设备上登录同一账号就能同步对话、连接与偏好。'
          }}
        </p>
        <AccessPreview @select="preview?.openAccessExample($event)" />
      </section>

      <section id="harnesses" class="reading" aria-labelledby="harnesses-title">
        <h2 id="harnesses-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          <span class="inline-block">一个工作区，</span
          ><span class="inline-block">四款 Harness</span>
        </h2>
        <p class="mt-6 text-zinc-300">
          {{
            demo
              ? '体验时可以直接使用分享者开放的 Harness 和模型，续问时也能随时切换对比。'
              : '用自己的订阅、账号或 API Key 连接。新建会话、开分支，或在续问时直接切换 Harness，都会自动派生分支并保留前后对话；每个项目还能记住各自常用的工具、模型与思考强度。'
          }}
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

      <section id="capabilities" class="capabilities-section" aria-labelledby="capabilities-title">
        <div class="reading mt-0">
          <h2 id="capabilities-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
            <span class="inline-block">不止聊天，</span><span class="inline-block">文件、终端与语音</span>
          </h2>
          <p class="mt-6 text-zinc-300">
            从多项目日常问答到部署机开发项目，Curio 把文件树与文本编辑器、交互终端、本地语音输入和分支阅读统一收进同一个工作区。
          </p>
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

      <section id="deploy" class="reading" aria-labelledby="deploy-title">
        <h2 id="deploy-title" class="text-3xl font-semibold tracking-tight sm:text-4xl">
          多平台部署
        </h2>
        <p class="mt-6 text-zinc-300">
          选择一台常用的电脑部署 Curio。Harness、语音模型和隔离环境只需在这台电脑上配置一次，其他设备打开浏览器即可使用。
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
          目前已在 x86_64 架构的 Linux 和 WSL2 上完成验证。Windows 原生环境和 macOS 正在适配中。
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
      <IntroAction label="开始使用 Curio" class="action primary">
        <ArrowUpRight :size="17" aria-hidden="true" />
      </IntroAction>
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
.primary {
  min-height: 2.875rem;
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
  header .action {
    padding-inline: 0.5rem;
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
