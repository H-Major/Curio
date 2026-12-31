<script setup lang="ts">
import { provideIntroLanguage } from '@/components/intro/language';

import { inject, onMounted, onBeforeUnmount, reactive, ref } from 'vue';
import { ArrowDown, ArrowRight, ArrowUp, Download, Github, Monitor, Plus, Sparkles } from 'lucide-vue-next';
import apple from '@/components/intro/apple.svg';
import githubMark from '@/components/intro/github-invertocat-white.svg';
import linux from '@/components/intro/linux.svg';
import windows from '@/components/intro/windows11.svg';
import { observeSceneMotion } from '@/components/intro/cardMotion';
import IntroSky from '@/components/intro/IntroSky.vue';
import IntroAuthor from '@/components/intro/IntroAuthor.vue';
import DeviceShowcase from '@/components/intro/DeviceShowcase.vue';
import AgentShowcase from '@/components/intro/AgentShowcase.vue';
import ToolsShowcase from '@/components/intro/ToolsShowcase.vue';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import { harnesses } from '@/components/intro/harnesses';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import HarnessShowcase from '@/components/intro/HarnessShowcase.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import DeploymentLink from '@/components/intro/DeploymentLink.vue';
import { APP_VERSION } from '@/lib/appVersion';
import { downloadRelease as bundledRelease, portalLinks, releaseAsset, repository } from '@/lib/projectLinks';
import { experienceKey } from '@/lib/experience';
import modelIconSources from '@/assets/icons/models/sources.json';
import { modelIconAsset } from '@/lib/modelIcon';
import type { ModelIconKey } from '@/lib/modelIconRules';

// Lead with the requested series, then prioritize flagship capability and adoption.
const featuredModels: ModelIconKey[] = [
  'chatgpt', 'gemini', 'deepseek', 'meta', 'kimi', 'minimax', 'zhipu', 'qwen',
  'hunyuan', 'ling', 'grok', 'doubao', 'mimo', 'mistral', 'gemma', 'stepfun',
  'cohere', 'nvidia', 'nova', 'longcat', 'wenxin', 'spark', 'perplexity',
];
const modelIcons: ModelIconKey[] = [
  ...featuredModels,
  ...(Object.keys(modelIconSources) as ModelIconKey[]).filter(
    (key) => key !== 'default' && key !== 'claude' && !featuredModels.includes(key),
  ),
  'claude',
];

const props = defineProps<{ portal?: boolean }>();
const { tr, english, toggleLanguage } = provideIntroLanguage();

const { connect } = portalLinks(window.location.hostname);

const published = props.portal
  ? document.querySelector<HTMLTitleElement>('title[data-curio-release]')?.dataset.curioRelease
  : undefined;
const downloadRelease = published && /^\d+\.\d+\.\d+$/.test(published)
  ? { version: published, prerelease: false }
  : bundledRelease;
const headerVersion = props.portal ? `v${downloadRelease.version}` : APP_VERSION;
const asset = (suffix: string) => releaseAsset(suffix, downloadRelease.version);

const demo = inject(experienceKey, null);
const header = ref<HTMLElement>();
const topMarker = ref<HTMLElement>();
const compact = ref(typeof IntersectionObserver === 'undefined');
const playingScenes = reactive(new Set<string>());
const highlights = [
  {
    id: 'devices',
    title: '多端互联',
    subtitle: '通过 Curio 官方中转服务器，用手机或电脑远程访问工作区。',
    description: '电脑从全部设备切到 Mac 和 Linux，手机在侧栏里独立切换设备。',
    component: DeviceShowcase,
  },
  {
    id: 'agents',
    title: '多 Agent 跨设备协作',
    subtitle: '帮 Agent 互留「联系方式」，剩下的就让它们自己聊。',
    description: '前端询问分页参数，后端联系已引用的文档 Agent 核对后回信，前端接入分页。',
    component: AgentShowcase,
  },
  {
    id: 'tools',
    title: '远程查看文件、运行命令',
    subtitle: 'Curio 内置文件管理器、编辑器、终端和 Git 工具，从手机、平板或电脑都能远程查看文件、修改代码、运行命令。',
    description: '在右侧栏查看源码、运行测试、核对 Git 差异，并查看上传的资料。',
    component: ToolsShowcase,
  },
];
let visibility: IntersectionObserver | undefined;
let sceneMotion: ReturnType<typeof observeSceneMotion>;
let headerSize: ResizeObserver | undefined;

onMounted(() => {
  const masthead = header.value;
  const page = masthead?.parentElement;
  if (!masthead || !page) return;
  sceneMotion = observeSceneMotion(page.querySelectorAll('[data-scene]'), (scene, playing) => {
    const id = scene.getAttribute('data-scene');
    if (!id) return;
    if (playing) playingScenes.add(id);
    else playingScenes.delete(id);
    scene.toggleAttribute('data-playing', playing);
  });
  sceneMotion?.setTopInset(Math.floor(masthead.getBoundingClientRect().height));
  if (topMarker.value && typeof IntersectionObserver !== 'undefined') {
    visibility = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.target === topMarker.value) compact.value = !entry.isIntersecting;
        else entry.target.toggleAttribute('data-playing', entry.isIntersecting);
      }
    });
    visibility.observe(topMarker.value);
    for (const scene of page.querySelectorAll('[data-sky]')) visibility.observe(scene);
  }
  if (typeof ResizeObserver === 'undefined') return;
  headerSize = new ResizeObserver(([entry]) => {
    const height = entry.borderBoxSize?.[0]?.blockSize ?? masthead.getBoundingClientRect().height;
    page.style.setProperty('--intro-offset', height + 12 + 'px');
    sceneMotion?.setTopInset(Math.floor(height));
  });
  headerSize.observe(masthead);
});
onBeforeUnmount(() => {
  sceneMotion?.disconnect();
  headerSize?.disconnect();
  visibility?.disconnect();
});

const downloads: {
  name: string;
  icon: string;
  architecture: string;
  packages: { label: string; href: string; recommended?: boolean }[];
}[] = [
  {
    name: 'Windows',
    icon: windows,
    architecture: 'x64',
    packages: [
      { label: '.exe 安装版', href: asset('windows-x64-setup.exe'), recommended: true },
      { label: 'ZIP 便携版', href: asset('windows-x64-portable.zip') },
    ],
  },
  {
    name: 'macOS',
    icon: apple,
    architecture: 'Apple 芯片 · macOS 14+',
    packages: [{ label: '.dmg', href: asset('macos-arm64.dmg') }],
  },
  {
    name: 'Linux',
    icon: linux,
    architecture: 'x86_64',
    packages: [
      { label: '.deb', href: asset('linux-amd64.deb') },
      { label: 'AppImage', href: asset('linux-x86_64.AppImage') },
      { label: 'tar.gz', href: asset('linux-x86_64.tar.gz') },
    ],
  },
];
const questions = demo
  ? [
      {
        title: '如何开始体验？',
        answer: '点首屏「立即体验Curio」，使用分享者开放的模型。',
      },
      {
        title: '体验内容会和谁共享？',
        answer: '所有体验者都能查看、编辑和删除共享工作区的草稿、附件和对话。',
      },
      {
        title: '如何换设备继续？',
        answer: '在新设备上打开同一条链接，点首屏「立即体验Curio」。',
      },
    ]
  : [
      {
        title: '五款 Harness 都要安装吗？',
        answer:
          '不用，接入一款就能开始。Curio 会自动查找电脑上已有的 AI 工具。如果输入框里还没有可用模型，打开「设置 → Harness 设置」，选一款工具安装并连接。',
      },
      {
        title: '订阅 ChatGPT 还要 API Key 吗？',
        answer:
          '如果订阅包含 Codex，就不用另配 API Key。在「设置 → Harness 设置 → Codex」里点「添加连接」，选择「登录 Codex」，按提示用 ChatGPT 账号授权。',
      },
      {
        title: '我有 API Key，怎么接入想用的模型？',
        answer:
          '模型需要通过支持它的 Harness 接入 Curio。在「设置 → Harness 设置」选择支持该模型的 Harness，点「添加连接」，选择对应的服务商或 API Key 选项，填入密钥并保存。连接成功后，在对话输入框选择模型。例如，OpenAI API Key 可以通过 Codex 接入。',
      },
      {
        title: '怎么用手机接着电脑上的任务？',
        answer:
          '在电脑上打开「设置 → 远程连接」，登录中转账号并允许其他设备连接。保持电脑在线并运行 Curio。用手机浏览器打开官网，点「远程连接」，登录同一账号后选中这台电脑。',
      },
      {
        title: '怎样让两个 Agent 一起做任务？',
        answer:
          '把另一个会话拖进输入框，或输入 @ 选择会话，再写下要协作的内容。例如，让前端 Agent 向后端确认接口参数。引用只允许发消息，不会开放对方的聊天记录或文件。',
      },
      {
        title: '用手机发出的命令在哪里执行？',
        answer:
          '命令在项目所在的电脑上执行。打开绑定了工作目录的开发项目，在右侧栏的「终端」里运行测试，再到「Git」查看改动。手机上不用安装开发工具。',
      },
      {
        title: '对话和文件保存在哪里？',
        answer:
          '对话、草稿和附件默认保存在运行 Curio 的电脑上。提问时，所选模型服务会收到问题、相关上下文和用到的文件内容。通过中转站连接时，中转站也能读取转发的内容。',
      },
    ];
</script>

<template>
  <div id="overview" class="overview" :lang="english ? 'en' : 'zh-CN'">
    <span ref="topMarker" class="absolute top-0 h-20 w-px" aria-hidden="true" />
    <header ref="header" class="masthead sticky top-0 z-20" :class="{ compact }">
      <div class="bar mx-auto flex flex-wrap items-center gap-x-2">
        <a
          href="#overview"
          :aria-label="tr('Curio 首页')"
          :aria-description="headerVersion"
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
              v-if="headerVersion"
              class="text-[11px] text-zinc-400 tabular-nums min-[380px]:text-xs sm:text-[13px]"
            >
              {{ headerVersion }}
            </span>
          </span>
        </a>
        <nav
          class="absolute left-1/2 hidden -translate-x-1/2 gap-4 text-[13px] text-zinc-300 min-[1180px]:flex"
          :aria-label="tr('页内导航')"
        >
          <a href="#overview">{{ tr('产品介绍') }}</a>
          <a href="#harnesses">Harness</a>
          <a href="#preview">{{ tr('演示') }}</a>
          <a href="#download">{{ tr('下载') }}</a>
          <a href="#faq">{{ tr('常见问题') }}</a>
        </nav>
        <div class="header-actions ml-auto flex items-center gap-2 max-[360px]:gap-1 sm:gap-3">
          <button
            type="button"
            class="language-switch"
            :lang="english ? 'zh-CN' : 'en'"
            :aria-label="english ? '切换到中文' : 'Switch to English'"
            @click="toggleLanguage"
          >
            {{ english ? '中文' : 'EN' }}
          </button>
          <a
            :href="repository"
            target="_blank"
            rel="noopener noreferrer"
            :aria-label="tr('GitHub 项目（新窗口打开）')"
            class="inline-flex min-h-11 items-center gap-1 text-sm text-zinc-300 hover:text-white max-[360px]:text-xs sm:gap-2"
          >
            <img :src="githubMark" alt="" width="19" height="19" class="shrink-0 object-contain" />
            GitHub
          </a>
          <a href="#download" class="action header-download">
            {{ tr('下载') }}
            <Download :size="16" aria-hidden="true" class="hidden min-[420px]:block" />
          </a>
        </div>
      </div>
      <p
        v-if="demo?.message"
        role="alert"
        class="mx-auto mt-1 w-fit max-w-4xl rounded-xl bg-zinc-950/90 px-4 py-2 text-center text-xs leading-5 text-amber-200"
      >
        {{ demo.message }}
      </p>
    </header>

    <main>
      <section class="hero text-center" aria-labelledby="intro-title">
        <IntroSky />
        <div class="headline">
          <div class="title-group">
            <p class="kicker"><Sparkles :size="14" aria-hidden="true" />{{ tr('开源个人 AI 工作台') }}</p>
            <h1 id="intro-title">
              <span class="wordmark">Curio</span>
              <span class="tagline">{{ tr('让你的 AI Agent 彼此连接') }}</span>
            </h1>
          </div>
          <p class="intro-copy">
            {{ tr('同时调用多款主流 Harness') }}<br />
            {{ tr('桌面端与移动端无缝互联') }}<br />
            {{ tr('让你的 Agent 跨会话、跨设备直接交流') }}
          </p>
          <button
            v-if="demo"
            type="button"
            class="action primary cursor-pointer disabled:opacity-60"
            :disabled="demo.busy"
            @click="demo.enter"
          >
            {{ tr('立即体验Curio') }}
            <ArrowRight :size="19" aria-hidden="true" />
          </button>
          <div v-else-if="portal" class="portal-actions">
            <a href="#download" class="action primary">
              <Download :size="18" aria-hidden="true" />{{ tr('下载体验 Curio') }}
            </a>
            <a :href="connect" class="action guide">
              <Monitor :size="18" aria-hidden="true" />{{ tr('远程连接') }}
            </a>
          </div>
          <a v-else href="#download" class="action primary">
            <Github :size="19" aria-hidden="true" />
            {{ tr('下载体验Curio') }}
            <ArrowDown :size="19" aria-hidden="true" />
          </a>
          <p v-if="demo" class="deploy-hint">{{ tr('无需安装，直接在浏览器中开始体验。') }}</p>
          <p v-else-if="!portal" class="deploy-hint">{{ tr('在自己的电脑上运行 Curio，桌面窗口、手机和浏览器随时接续。') }}</p>
          <IntroAuthor signature />
        </div>
      </section>

      <div class="reading intro-questions">
        <ul>
          <li>{{ tr('同时用几款 Harness，窗口切不过来了？') }}</li>
          <li>{{ tr('好几台电脑在跑任务，进度得挨个查？') }}</li>
          <li>{{ tr('多个 Agent 一起干活，还得你来回传话？') }}</li>
        </ul>
        <p class="intro-invitation">{{ tr('来试试 Curio！') }}</p>
      </div>

      <section
        v-for="item in highlights"
        :id="item.id"
        :key="item.id"
        class="reading highlight"
        :aria-labelledby="item.id + '-title'"
      >
        <h2 :id="item.id + '-title'" class="section-title">{{ tr(item.title) }}</h2>
        <p class="subtitle">{{ tr(item.subtitle) }}</p>
        <figure :data-scene="item.id" role="img" :aria-label="tr(item.description)">
          <component :is="item.component" :playing="playingScenes.has(item.id)" inert />
        </figure>
      </section>

      <section id="harnesses" class="reading" aria-labelledby="harnesses-title">
        <h2 id="harnesses-title" class="section-title">
          <span class="inline-block">{{ tr('一个工作区，') }}</span
          ><span class="inline-block">{{ tr('五款 Harness') }}</span>
        </h2>
        <ul class="harness-list">
          <li v-for="item in harnesses" :key="item.icon_key">
            <HarnessIcon :harness="item.icon_key" :size="42" />
            <span>{{ item.display_name }}</span>
          </li>
        </ul>
        <p class="subtitle">
          <template v-if="demo">{{ tr('选用分享者开放的模型。') }}</template>
          <template v-else>
            <span>{{ tr('用订阅、账号或 API Key 连接，') }}</span>
            <span>{{ tr('更多 Harness 适配中。') }}</span>
            <span class="basis-full">{{ tr('开箱即用，自动识别本机已安装的 Harness。') }}</span>
          </template>
        </p>
        <HarnessShowcase :playing="playingScenes.has('harnesses')" />
      </section>

      <WorkspacePreview :scene-active="playingScenes.has('preview')">
        <h2 id="preview-title" class="section-title">{{ tr('实机预览') }}</h2>
      </WorkspacePreview>

      <section id="download" class="reading" aria-labelledby="download-title">
        <h2 id="download-title" class="section-title">{{ tr('下载 Curio') }}</h2>
        <p class="subtitle flex items-center justify-center gap-2">
          v{{ downloadRelease.version }}
          <span
            class="rounded-full px-2.5 py-0.5 text-xs font-medium"
            :class="downloadRelease.prerelease
              ? 'bg-amber-400/12 text-amber-200'
              : 'bg-emerald-400/12 text-emerald-200'"
          >
            {{ downloadRelease.prerelease ? tr('预发布') : tr('正式版') }}
          </span>
        </p>
        <p class="mt-2 px-3 text-center text-sm text-balance text-zinc-400">
          {{ tr('安装包由 GitHub 分发，国内下载可能较慢。如有需要，可尝试使用代理。') }}
        </p>
        <ul class="mt-12 grid grid-cols-3 gap-y-8 divide-x divide-white/12 text-center sm:mt-16">
          <li
            v-for="platform in downloads"
            :key="platform.name"
            class="row-span-2 grid grid-rows-subgrid justify-items-center px-1.5 sm:px-5"
          >
            <div>
              <img
                :src="platform.icon"
                alt=""
                width="64"
                height="64"
                class="mx-auto mb-4 size-10 invert sm:mb-6 sm:size-16"
              />
              <h3 class="text-base font-medium sm:text-2xl">{{ platform.name }}</h3>
              <p class="mt-1 text-xs text-balance text-zinc-400 sm:text-sm">
                {{ tr(platform.architecture) }}
              </p>
            </div>
            <div class="flex w-full max-w-64 flex-wrap content-start gap-2 sm:gap-3">
              <a
                v-for="pkg in platform.packages"
                :key="pkg.label"
                :href="pkg.href"
                class="download-option"
                rel="noreferrer"
              >
                <Download :size="17" aria-hidden="true" class="hidden md:block" />
                {{ tr(pkg.label) }}
                <span v-if="pkg.recommended" class="download-recommendation">
                  <template v-if="english">
                    <span class="download-recommendation-short">Best</span>
                    <span class="download-recommendation-full">{{ tr('推荐') }}</span>
                  </template>
                  <template v-else>{{ tr('推荐') }}</template>
                </span>
              </a>
            </div>
          </li>
        </ul>
        <div class="mt-5 grid gap-y-3 text-sm leading-relaxed text-zinc-400 md:grid-cols-3">
          <p class="px-3 md:px-5">
            <strong class="md:sr-only">Windows&#x3000;</strong>{{ tr('当前版本尚未进行数字签名，首次运行时可能出现安全提示。点击') }}<strong>{{ tr('「更多信息」→「仍要运行」') }}</strong>{{ tr('。') }}
          </p>
          <p class="px-3 md:px-5">
            <strong class="md:sr-only">macOS&#x3000;</strong>{{ tr('打开 DMG，将 Curio 拖入') }}<strong>{{ tr('「应用程序」') }}</strong>{{ tr('文件夹，然后从那里启动。') }}
          </p>
        </div>
      </section>

      <section id="models" class="reading" aria-labelledby="models-title">
        <h2 id="models-title" class="section-title">{{ tr('支持的模型') }}</h2>
        <ul class="model-icons" role="list">
          <li v-for="model in modelIcons" :key="model">
            <img
              :src="modelIconAsset(model, 'dark')"
              :alt="model"
              width="32"
              height="32"
              loading="lazy"
              decoding="async"
            />
          </li>
        </ul>
        <p class="subtitle text-sm">{{ tr('模型需要通过支持它的 Harness 接入 Curio。') }}</p>
      </section>

      <section id="faq" class="reading" aria-labelledby="faq-title">
        <h2 id="faq-title" class="section-title mb-9">{{ tr('常见问题') }}</h2>
        <!-- 将折叠项单独分组，减少 Safari 阅读器把问题列表与其他栏目合并为正文的机会。 -->
        <div>
          <details
            v-for="item in questions"
            :key="item.title"
            class="group border-b border-white/12 first-of-type:border-t"
          >
            <summary class="flex cursor-pointer items-center justify-between gap-6 py-5 font-medium text-balance">
              {{ tr(item.title) }}
              <Plus
                class="shrink-0 text-zinc-400 group-open:rotate-45"
                :size="20"
                aria-hidden="true"
              />
            </summary>
            <p class="pb-6 text-zinc-400">{{ tr(item.answer) }}</p>
          </details>
        </div>
      </section>
    </main>

    <footer class="text-center">
      <h2 class="section-title">{{ tr('部署自己的 Curio') }}</h2>
      <div class="mt-7 flex flex-wrap justify-center gap-3 px-4">
        <a href="#download" class="action primary">
          <Github :size="19" aria-hidden="true" />
          {{ tr('下载体验Curio') }}
        </a>
        <DeploymentLink class="action guide">{{ tr('GitHub 部署指南') }}</DeploymentLink>
      </div>
      <IntroAuthor class="mt-16 px-3" />
      <div class="footer-row">
        <span>Curio · AGPL-3.0-only</span>
        <a
          href="#overview"
          class="inline-flex items-center gap-1 py-3 text-zinc-300 hover:text-white"
        >
          {{ tr('回到顶部') }} <ArrowUp :size="16" aria-hidden="true" />
        </a>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.overview {
  font-family: 'PingFang SC', system-ui, -apple-system, 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif;
  position: relative;
  isolation: isolate;
  background: var(--brand-canvas);
  padding-bottom: env(safe-area-inset-bottom);
  --section-gap: clamp(5rem, 10vw, 9rem);
}
.overview main > :deep(section[id]) {
  scroll-margin-top: var(--intro-offset, 6rem);
}
.masthead {
  padding: 10px 0;
}
.bar {
  position: relative;
  width: calc(100% - 2rem);
  max-width: 1240px;
  min-height: 54px;
  padding-inline: 14px;
  border: 1px solid transparent;
  border-radius: 28px;
  transition:
    max-width 0.4s var(--ease-standard),
    background-color 0.3s,
    border-color 0.3s;
}
.compact .bar {
  max-width: 1088px;
  background: var(--brand-header);
  border-color: var(--brand-panel-border);
  backdrop-filter: blur(22px) saturate(150%);
  box-shadow: var(--brand-header-shadow);
}
.language-switch {
  min-width: 2.5rem;
  min-height: 44px;
  cursor: pointer;
  color: #e4e4e7;
  font-size: 0.8125rem;
  font-weight: 600;
}
.language-switch:hover {
  color: white;
}
.overview:lang(en) .tagline {
  text-wrap: balance;
}
.overview:lang(en) .inline-block + .inline-block {
  margin-inline-start: 0.22em;
}
@media (width >= 960px) {
  .overview:lang(en) .hero {
    --hero-tagline-size: clamp(1.625rem, calc((100vw - 46rem) / 12), min(3vw, 2.625rem));
  }
  .overview:lang(en) .title-group {
    max-width: max(20rem, calc(100vw - 46rem));
  }
  .overview:lang(en) .intro-copy {
    margin-top: 4.5rem;
  }
}
@media (width < 480px) {
  .header-actions {
    gap: 0.25rem;
    font-size: 0.75rem;
  }
  .header-actions a, .language-switch {
    font-size: inherit;
  }
  .language-switch {
    min-width: 2rem;
  }
}
@media (width < 375px) {
  .bar {
    column-gap: 2px;
  }
  .header-actions .header-download {
    padding-inline: 0.3125rem;
  }
  .bar > a {
    gap: 0.25rem;
  }
  .bar > a img {
    width: 20px;
    height: 20px;
  }
  .header-actions a, .language-switch {
    font-size: 0.6875rem;
  }
  .header-actions img {
    width: 15px;
  }
}
nav a {
  transition: color 0.18s;
}
nav a:hover {
  color: white;
}
.action {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding-inline: 1.35rem;
  min-height: 46px;
  border-radius: 999px;
  font-size: 0.9375rem;
  font-weight: 500;
  background: white;
  color: var(--brand-action-text);
  transition:
    background-color 0.18s,
    transform 0.18s;
}
.header-download {
  flex-shrink: 0;
  white-space: nowrap;
  padding-inline: 1rem;
  min-height: 36px;
  margin-right: -6px;
  font-size: 0.875rem;
}
.action:hover {
  background: var(--brand-action-hover);
}
.guide {
  color: white;
  background: transparent;
  border: 1px solid var(--brand-panel-border);
}
.guide:hover {
  background: var(--brand-device-selected);
}
.portal-actions {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: clamp(0.5rem, 2.5vw, 0.875rem);
}
.portal-actions .action {
  justify-content: center;
  padding-inline: clamp(0.375rem, 12vw - 2rem, 1.5rem);
  font-size: clamp(0.75rem, 3.6vw, 0.9375rem);
  gap: clamp(0.25rem, 1.6vw, 0.5625rem);
}
.portal-actions .primary {
  font-weight: 600;
}
.portal-actions .guide {
  border-color: #ffffff66;
  background: #14204059;
}
.portal-actions .guide:hover {
  background: var(--brand-device-selected);
}
.primary:hover {
  transform: translateY(-2px);
}
.hero {
  position: relative;
  padding-block: clamp(3rem, 7.6vh, 6.5rem) clamp(2.5rem, 6vh, 4.75rem);
  padding-inline: 1rem;
  --hero-tagline-size: clamp(1.625rem, 3vw, 2.625rem);
}
@media (width >= 960px) {
  .hero {
    padding-inline: 0;
  }
  .headline {
    position: relative;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    place-items: center;
    width: 100%;
  }
  .title-group {
    grid-column: 2;
  }
  .headline > :not(.title-group, .signature) {
    grid-column: 1 / -1;
  }
  .headline > .signature {
    position: absolute;
    grid-area: 1 / 3 / 2 / 4;
    inset-inline: 0;
    bottom: calc(var(--hero-tagline-size) * 0.65);
    margin-inline: auto;
    max-width: calc(100% - 1rem);
    transform: translateY(50%);
  }
}
.kicker {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  color: var(--brand-link);
  font-size: 0.8125rem;
  letter-spacing: 0.14em;
}
h1 {
  margin: 0.75rem 0 0;
  font-size: var(--hero-tagline-size);
  line-height: 1.3;
  font-weight: 500;
  letter-spacing: -0.025em;
}
.tagline {
  display: block;
}
.wordmark {
  display: block;
  width: fit-content;
  margin: 0 auto 0.75rem;
  padding-right: 0.02em;
  font-size: clamp(4rem, 6.5vw, 5.625rem);
  font-weight: 600;
  line-height: 1.1;
  letter-spacing: -0.02em;
  background: var(--brand-highlight);
  background-clip: text;
  color: transparent;
}
.intro-copy {
  margin: 1.25rem auto 1.75rem;
  line-height: 1.8;
  color: var(--brand-hero-copy);
  text-wrap: balance;
}
.deploy-hint {
  margin-top: 0.875rem;
  font-size: 0.8125rem;
  color: var(--brand-hero-copy);
}
.reading {
  width: min(740px, 90%);
  margin: var(--section-gap) auto 0;
  line-height: 1.75;
}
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
  margin-top: 0;
  font-size: clamp(1.0625rem, 4.4vw, 1.4375rem);
  text-align: center;
  text-wrap: balance;
}
.intro-questions ul {
  display: grid;
  gap: 0.375rem;
  color: #e5ddd3;
  font-family: 'Curio Questions', 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif;
}
.intro-invitation {
  margin-top: 0.75rem;
  color: color-mix(in srgb, var(--brand-hero-copy) 78%, white);
  font-family: 'Curio Invitation', 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif;
  font-weight: 500;
}
.intro-questions + .highlight {
  margin-top: calc(var(--section-gap) / 2);
}
.section-title {
  text-align: center;
  font-size: clamp(1.625rem, 3vw, 2.5rem);
  font-weight: 500;
  line-height: 1.4;
  letter-spacing: -0.03em;
  text-wrap: balance;
}
.subtitle {
  margin: 1.125rem auto 0;
  max-width: 35em;
  color: var(--brand-note);
  text-align: center;
  text-wrap: balance;
}
.highlight {
  --figure-gap: clamp(1.5rem, 4vw, 3rem);
  width: min(980px, 100%);
  text-align: center;
}
.highlight .subtitle,
.highlight h2 {
  padding-inline: 1rem;
}
.highlight figure {
  position: relative;
  isolation: isolate;
  margin-top: var(--figure-gap);
  text-align: left;
  line-height: 1.5;
  color: var(--text-primary);
  pointer-events: none;
  user-select: none;
  container-type: inline-size;
}
.highlight figure::before {
  content: '';
  position: absolute;
  z-index: -1;
  inset: -12% 0 -8%;
  background:
    radial-gradient(ellipse 50% 58% at 32% 45%, #437eff66, transparent),
    radial-gradient(ellipse 50% 54% at 74% 55%, #8350ff70, transparent);
  mask-image:
    linear-gradient(90deg, transparent, black 16%, black 84%, transparent),
    linear-gradient(transparent, black 22%, black 78%, transparent);
  mask-composite: intersect;
}
#devices .subtitle {
  color: var(--brand-hero-copy);
  text-shadow: 0 1px 6px #00132f88;
}
#agents figure {
  margin-top: calc(var(--figure-gap) / 2);
}
#agents figure::before {
  transform: scaleX(-1);
}
#tools figure::before {
  background:
    radial-gradient(ellipse 48% 54% at 34% 56%, #314bdb66, transparent),
    radial-gradient(ellipse 42% 55% at 72% 48%, #1896b455, transparent);
}
#harnesses {
  width: min(900px, 90%);
  container-type: inline-size;
}
#harnesses .subtitle {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  max-width: none;
  font-size: clamp(0.875rem, 3.95cqi, 1rem);
}
#harnesses .subtitle:lang(en) {
  column-gap: 0.25em;
}
#harnesses figure {
  margin-inline: auto;
}
@media (width >= 640px) {
  #harnesses figure {
    max-width: 640px;
    padding-block: 1.5rem;
  }
}
.harness-list {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 1.75rem;
  margin: clamp(1.5rem, 4vw, 2.25rem) auto 0;
  font-weight: 500;
  line-height: 1.4;
}
.harness-list li {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.875rem;
  white-space: nowrap;
}
@container (width < 46rem) {
  .harness-list {
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 1.5rem 0;
    font-size: clamp(0.75rem, 4cqi, 0.875rem);
  }
  .harness-list li {
    grid-column: span 2;
    gap: 0.625rem;
    padding-inline: 0.25rem;
    text-align: center;
    white-space: normal;
    text-wrap: balance;
    overflow-wrap: anywhere;
  }
  .harness-list li:nth-child(n + 4) {
    grid-column: span 3;
  }
  .harness-list .harness-icon {
    grid-template: minmax(0, 1fr) / minmax(0, 1fr);
  }
}
main > #preview {
  margin-top: var(--section-gap);
}
#download {
  width: min(1160px, 96%);
}
#download strong {
  color: var(--color-zinc-200);
  font-weight: 500;
}
.model-icons {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: clamp(0.875rem, 2.8vw, 1.5rem);
  margin-top: 1.75rem;
}
.model-icons img {
  display: block;
  width: clamp(1.5rem, 5vw, 2rem);
  height: auto;
  aspect-ratio: 1;
  object-fit: contain;
}
.download-option {
  position: relative;
  display: inline-flex;
  flex: 1 0 auto;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  min-height: clamp(44px, 5vw, 52px);
  padding: 0.5rem clamp(0.25rem, 1vw, 1rem);
  border: 1px solid var(--brand-panel-border);
  border-radius: 999px;
  background: var(--brand-panel);
  color: white;
  font-size: clamp(0.75rem, 2vw, 1rem);
  transition: background-color 0.18s;
}
.download-option:is(:hover, :focus-visible) {
  background: var(--brand-device-selected);
}
.download-option:first-child {
  flex-basis: 100%;
}
.download-recommendation {
  padding: 0 0.5rem;
  border-radius: 999px;
  background: var(--brand-device-selected);
  color: var(--brand-link);
  font-size: 0.75rem;
  line-height: 1.25rem;
  white-space: nowrap;
}
.download-recommendation-short {
  display: none;
}
@media (width < 640px) {
  .download-recommendation-short {
    display: inline;
  }
  .download-recommendation-full {
    display: none;
  }
  .download-recommendation {
    position: absolute;
    top: 0;
    left: 50%;
    translate: -50% -50%;
    background: var(--brand-toolbar);
  }
}
summary::-webkit-details-marker {
  display: none;
}
summary svg {
  transition: rotate 0.25s;
}
footer {
  margin-top: var(--section-gap);
  padding: clamp(4rem, 7vw, 7rem) 0 1.25rem;
  background: var(--brand-haze);
  border-top: 1px solid var(--brand-panel-border);
}
.footer-row {
  width: min(1140px, 90%);
  margin: 3rem auto 0;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-top: 1px solid var(--brand-panel-border);
  font-size: 0.8125rem;
  color: var(--brand-note);
  padding-top: 0.875rem;
}
@media (prefers-reduced-motion: no-preference) {
  :global(html:has(#overview)) {
    scroll-behavior: smooth;
  }
  .hero :where(.kicker, h1, .signature, .intro-copy, .primary, .portal-actions .guide, .deploy-hint) {
    animation: arrive 0.8s var(--ease-standard) backwards;
  }
  .hero h1 {
    animation-delay: 70ms;
  }
  .hero .signature,
  .hero .intro-copy {
    animation-delay: 140ms;
  }
  .hero :is(.primary, .portal-actions .guide, .deploy-hint) {
    animation-delay: 210ms;
  }
  @keyframes arrive {
    from {
      opacity: 0;
      translate: 0 18px;
    }
  }
}
@media (width < 640px) {
  .bar {
    width: calc(100% - 1rem);
    padding-inline: 10px;
  }
  .hero {
    padding-block: clamp(1rem, 3.4svh, 2rem) 1.5rem;
  }
  .intro-copy {
    font-size: clamp(0.8125rem, 3.7vw, 1rem);
  }
  .intro-copy:lang(en) {
    font-size: clamp(0.75rem, 3.65vw, 1rem);
  }
  .deploy-hint {
    font-size: 0.75rem;
  }
  .section-title {
    font-size: min(6.65vw, 1.875rem);
  }
  .subtitle {
    font-size: 0.9375rem;
  }
  /* Let the copy use the transparent top of the Agent demo. */
  #agents .section-title,
  #agents .subtitle {
    position: relative;
    top: 30px;
    z-index: 1;
  }
  .header-download {
    padding-inline: 0.625rem;
  }
}
@media (width < 380px) {
  .portal-actions svg {
    width: 15px;
    height: 15px;
  }
  .bar {
    padding-inline: 5px;
  }
  .header-download {
    margin-right: 0;
    padding-inline: 0.5rem;
    font-size: 0.75rem;
  }
  .hero {
    padding-inline: 0.375rem;
  }
  .hero h1 {
    font-size: min(6.75vw, 1.4375rem);
  }
}
@media (height < 760px) {
  .hero {
    padding-block: 1.5rem 2rem;
  }
  .wordmark {
    font-size: clamp(3.5rem, 9svh, 4.25rem);
  }
  .intro-copy {
    margin-block: 0.875rem 1.25rem;
  }
}
</style>
