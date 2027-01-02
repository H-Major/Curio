<script setup lang="ts">
import { provideIntroLanguage } from '@/components/intro/language';

import { inject, onMounted, onUnmounted, reactive, ref, watch } from 'vue';
import type { Component } from 'vue';
import { useIntroMotion } from './useIntroMotion';
import { highlights, introQuestions, introRelease, modelIcons } from './content';
import { ArrowDown, ArrowRight, ArrowUp, Clock3, Copy, Download, Github, Monitor, Plus, Sparkles } from 'lucide-vue-next';
import githubMark from '@/components/intro/github-invertocat-white.svg';
import IntroCopy from './IntroCopy.vue';
import IntroSky from '@/components/intro/IntroSky.vue';
import IntroAuthor from '@/components/intro/IntroAuthor.vue';
import FirstUseShowcase from '@/components/intro/FirstUseShowcase.vue';
import WorkspacePreview from '@/components/intro/WorkspacePreview.vue';
import { harnesses } from '@/components/intro/harnesses';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import DeploymentLink from '@/components/intro/DeploymentLink.vue';
import { copyToClipboard } from '@/lib/utils';
import { defaultRelayOrigin, portalLinks, repository } from '@/lib/projectLinks';
import { experienceKey } from '@/lib/experience';
import { modelIconAsset } from '@/lib/modelIcon';
import { isMobileDevice } from '@/lib/workspaceLayout';

const props = defineProps<{ portal: boolean; layout: Component; initialMobile: boolean }>();
const { tr, english, toggleLanguage } = provideIntroLanguage();
const desktopDevice = !isMobileDevice();

const { connect } = portalLinks(window.location.hostname);
const demo = inject(experienceKey, null);
const { headerVersion, downloadRelease, downloads, armPackages } = introRelease(props.portal);
const architectures = [
  { key: 'x64', label: 'x86_64' },
  { key: 'arm64', label: 'ARM64' },
] as const;
const installCommand = `curl -fsSL ${defaultRelayOrigin}/install.sh | bash`;
const copyLabel = ref('复制命令');
let resetCopy: number | undefined;
async function copyInstallCommand() {
  const copied = await copyToClipboard(installCommand).catch(() => false);
  copyLabel.value = copied ? '已复制' : '请手动复制';
  window.clearTimeout(resetCopy);
  resetCopy = window.setTimeout(() => { copyLabel.value = '复制命令'; }, 2500);
}
onUnmounted(() => window.clearTimeout(resetCopy));

const questions = introQuestions(!!demo);
const { header, topMarker, compact, playingScenes } = useIntroMotion(() => props.layout);
const previewMobile = ref(props.initialMobile);
const switched = ref(false);
watch(() => props.layout, () => { switched.value = true; }, { once: true });
const expanded = reactive(new Set<string>());

// The preceding previews settle their heights in the first ResizeObserver delivery.
// Resolve direct links after that layout, unless the visitor has already navigated away.
onMounted(() => {
  const id = location.hash.slice(1);
  if (!['first-use', 'harnesses', 'agents', 'tools', 'download'].includes(id)) return;
  const target = document.getElementById(id);
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      if (!target?.isConnected || location.hash !== '#' + id) return;
      // Keep the whole animation below the fixed header, even on short screens.
      const short =
        (id === 'agents' || id === 'tools') &&
        target.offsetHeight + (header.value?.offsetHeight ?? 0) + 12 > window.innerHeight;
      target.scrollIntoView({
        block: id === 'first-use' ? 'center' : short ? 'end' : 'start',
        behavior: 'instant',
      });
    });
  });
});

function rememberQuestion(title: string, event: Event) {
  if ((event.target as HTMLDetailsElement).open) expanded.add(title);
  else expanded.delete(title);
}
</script>

<template>
  <div id="overview" class="overview" :class="{ switched }" :lang="english ? 'en' : 'zh-CN'">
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
          <a href="#preview">{{ tr('演示') }}</a>
          <a href="#harnesses">Harness</a>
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

    <component :is="layout">
      <template #hero="{ actionsFirst }">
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
            <IntroCopy v-if="!actionsFirst || !portal || demo" />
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
            <IntroCopy v-if="actionsFirst && portal && !demo" />
            <p v-if="demo" class="deploy-hint">{{ tr('无需安装，直接在浏览器中开始体验。') }}</p>
            <p v-else-if="!portal" class="deploy-hint">{{ tr('在自己的电脑上运行 Curio，桌面窗口、手机和浏览器随时接续。') }}</p>
            <IntroAuthor signature />
          </div>
        </section>
      </template>
      <template #highlights>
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
      </template>
      <template #harnesses>
        <section
          id="harnesses"
          class="reading"
          :class="{ 'desktop-harnesses': desktopDevice }"
          aria-labelledby="harnesses-title"
        >
          <h2 id="harnesses-title" class="section-title">
            <span>{{ tr('开箱即用') }}</span>
            <span>{{ tr('一键导入本机配置和已有项目') }}</span>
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
              <span>{{ tr('开箱即用，自动识别本机已安装的 Harness') }}</span>
              <span>{{ tr('用订阅账号或 API Key 连接') }}</span>
              <span>{{ tr('更多 Harness 适配中') }}</span>
            </template>
          </p>
          <figure
            v-if="!demo"
            id="first-use"
            data-scene="first-use"
            role="img"
            :aria-label="tr('首次使用时自动识别 Harness 和连接，一键安装 OpenCode，导入项目和会话后在侧栏查看。')"
          >
            <FirstUseShowcase
              :playing="playingScenes.has('first-use')"
              :desktop-layout="desktopDevice"
              inert
            />
          </figure>
        </section>
      </template>
      <template #preview="{ controlsAbove }">
        <WorkspacePreview
          v-model:mobile="previewMobile"
          :controls-above="controlsAbove"
          :scene-active="playingScenes.has('preview')"
        >
          <h2 id="preview-title" class="section-title">{{ tr('实机预览') }}</h2>
        </WorkspacePreview>
      </template>
      <template #download>
        <section id="download" class="reading" aria-labelledby="download-title">
          <h2 id="download-title" class="section-title">{{ tr('下载 Curio 桌面端') }}</h2>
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
          <table class="download-table" aria-labelledby="download-title">
            <thead>
              <tr>
                <th scope="col">{{ tr('操作系统') }}</th>
                <th v-for="arch in architectures" :key="arch.key" scope="col">{{ arch.label }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="platform in downloads" :key="platform.name">
                <th scope="row">
                  <div class="download-system">
                    <img :src="platform.icon" alt="" width="34" height="34" class="invert" />
                    <span>{{ platform.name }}</span>
                  </div>
                </th>
                <td v-for="arch in architectures" :key="arch.key">
                  <div v-if="platform[arch.key].length" class="download-options">
                    <template v-for="pkg in platform[arch.key]" :key="pkg.label">
                      <a
                        v-if="pkg.href"
                        :href="pkg.href"
                        class="download-option"
                        rel="noreferrer"
                        :aria-label="platform.name + ' ' + arch.label + ' ' + tr(pkg.label)"
                      >
                        <Download :size="16" aria-hidden="true" />
                        {{ tr(pkg.label) }}
                        <span v-if="pkg.recommended" class="download-recommendation">
                          {{ tr('推荐') }}
                        </span>
                      </a>
                      <button
                        v-else
                        type="button"
                        disabled
                        class="download-option"
                        :title="tr('暂未发布')"
                        :aria-label="[platform.name, arch.label, tr(pkg.label), tr('暂未发布')].join(' ')"
                      >
                        <Clock3 :size="16" aria-hidden="true" />
                        {{ tr(pkg.label) }}
                      </button>
                    </template>
                  </div>
                  <p v-else class="download-unsupported">{{ tr('不支持 Intel 芯片的 Mac') }}</p>
                  <p v-if="platform.name === 'macOS' && arch.key === 'arm64'" class="download-requirement">
                    {{ tr('Apple 芯片 · macOS 14+') }}
                  </p>
                </td>
              </tr>
            </tbody>
          </table>
          <div class="install-command">
            <span>{{ tr('Linux 和 macOS 一行安装') }}</span>
            <code>{{ installCommand }}</code>
            <button type="button" aria-live="polite" @click="copyInstallCommand">
              <Copy :size="16" aria-hidden="true" />
              {{ tr(copyLabel) }}
            </button>
          </div>
          <div class="download-notes">
            <p v-if="!armPackages">
              <Clock3 :size="14" aria-hidden="true" class="inline-block align-[-2px]" />
              {{ tr('Windows 和 Linux 的 ARM64 版本暂未发布。') }}
            </p>
            <p>
              <strong>Windows&#x3000;</strong>{{ tr('当前版本尚未进行数字签名，首次运行时可能出现安全提示。点击') }}<strong>{{ tr('「更多信息」→「仍要运行」') }}</strong>{{ tr('。') }}
            </p>
            <p>
              <strong>macOS&#x3000;</strong>{{ tr('打开 DMG，将 Curio 拖入') }}<strong>{{ tr('「应用程序」') }}</strong>{{ tr('文件夹，然后从那里启动。') }}
            </p>
          </div>
        </section>
      </template>
      <template #models>
        <section id="models" class="reading" aria-labelledby="models-title">
          <h2 id="models-title" class="section-title">{{ tr('模型与供应商') }}</h2>
          <ul class="model-icons" role="list">
            <li v-for="model in modelIcons" :key="model">
              <img
                :src="modelIconAsset(model, 'dark')"
                :alt="model"
                :class="{ 'model-icon-monochrome': model === 'claude' }"
                width="32"
                height="32"
                loading="lazy"
                decoding="async"
              />
            </li>
          </ul>
          <p class="subtitle text-sm">
            {{ tr('在 API Key 管理中配置供应商或聚合平台') }}
          </p>
        </section>
      </template>
      <template #faq>
        <section id="faq" class="reading" aria-labelledby="faq-title">
          <h2 id="faq-title" class="section-title mb-9">{{ tr('常见问题') }}</h2>
          <!-- 将折叠项单独分组，减少 Safari 阅读器把问题列表与其他栏目合并为正文的机会。 -->
          <div>
            <details
              v-for="item in questions"
              :key="item.title"
              :open="expanded.has(item.title)"
              class="group border-b border-white/12 first-of-type:border-t"
              @toggle="rememberQuestion(item.title, $event)"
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
      </template>
    </component>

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
.overview main > :deep(section[id]),
#first-use {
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
#harnesses figure {
  --figure-gap: clamp(1.5rem, 4vw, 2.5rem);
  max-width: 824px;
  margin-inline: auto;
}
.highlight figure,
#harnesses figure {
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
/* The global reduced-motion duration can otherwise defer the measured heights by one frame. */
@media (prefers-reduced-motion: reduce) {
  .highlight figure :deep(*),
  #first-use :deep(*) {
    transition-property: none;
  }
}
.highlight figure::before,
#harnesses figure::before {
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
#agents,
#tools {
  scroll-margin-bottom: 8px;
}
#agents figure {
  /* Pull the demo's transparent top into the gap below the copy. */
  margin-top: calc(var(--figure-gap) / 2 - min(5vw, 55px));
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
#harnesses-title > span {
  display: block;
}
#harnesses-title:lang(en) > span:last-child {
  font-size: min(1em, 4.9cqi);
}
#harnesses .subtitle,
#models .subtitle {
  max-width: none;
}
#harnesses .subtitle {
  font-size: clamp(0.875rem, 3.95cqi, 1rem);
}
#harnesses .subtitle > span {
  display: block;
}
.harness-list {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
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
@container (width >= 46rem) {
  .desktop-harnesses .section-title {
    font-size: clamp(1.625rem, 2.7vw, 2rem);
  }
  .desktop-harnesses .harness-list {
    max-width: 37rem;
    gap: 1rem;
    margin-top: 1.5rem;
    font-size: 0.9375rem;
  }
  .desktop-harnesses .subtitle {
    font-size: 0.9375rem;
  }
}
@container (width < 46rem) {
  .harness-list {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1.5rem 0;
    font-size: clamp(0.75rem, 4cqi, 0.875rem);
  }
  .harness-list li {
    gap: 0.625rem;
    padding-inline: 0.25rem;
    text-align: center;
    white-space: normal;
    text-wrap: balance;
    overflow-wrap: anywhere;
  }
  .harness-list .harness-icon {
    grid-template: minmax(0, 1fr) / minmax(0, 1fr);
  }
}
#download {
  width: min(1160px, 96%);
}
#download strong {
  color: var(--color-zinc-200);
  font-weight: 500;
}
#models {
  /* 14 icons at 2rem plus 13 gaps at 1.5rem. */
  width: min(47.5rem, 90%);
}
.model-icons {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: clamp(0.875rem, 2.8vw, 1.5rem);
  margin-top: 0.875rem;
}
.model-icons img {
  display: block;
  width: clamp(1.5rem, 5vw, 2rem);
  height: auto;
  aspect-ratio: 1;
  object-fit: contain;
}
.model-icons .model-icon-monochrome {
  filter: brightness(0) invert(1);
}
.install-command {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 0.5rem 1rem;
  width: fit-content;
  margin: 1.5rem auto 0;
  padding: 0.5rem 1rem;
  border: 1px solid var(--brand-panel-border);
  border-radius: 1rem;
  background: var(--brand-panel);
  font-size: 0.875rem;
  color: var(--brand-note);
}
.install-command code {
  color: white;
  user-select: all;
  overflow-wrap: anywhere;
}
.install-command button {
  display: flex;
  gap: 0.375rem;
  align-items: center;
  min-height: 44px;
  color: var(--brand-link);
}
.install-command button:is(:hover, :focus-visible) {
  color: white;
}
.download-table {
  width: 100%;
  table-layout: fixed;
  margin-top: clamp(1.75rem, 4vw, 3rem);
  text-align: center;
}
.download-table th {
  font-weight: 500;
}
.download-table thead th {
  padding-bottom: 0.875rem;
  color: var(--brand-note);
  font-size: 0.9375rem;
}
.download-table th:first-child {
  width: 20%;
  padding-left: 2%;
  text-align: left;
}
.download-table tr {
  border-bottom: 1px solid var(--brand-panel-border);
}
.download-table td {
  padding: 1.5rem clamp(0.5rem, 2vw, 1.75rem);
}
.download-system, .download-options, .download-option {
  display: flex;
  align-items: center;
}
.download-system {
  gap: 0.875rem;
  font-size: clamp(1.125rem, 2vw, 1.375rem);
}
.download-options {
  justify-content: center;
  gap: 0.625rem;
  flex-wrap: wrap;
}
.download-option {
  justify-content: center;
  gap: 0.375rem;
  min-height: 44px;
  padding: 0.5rem clamp(0.75rem, 1.15vw, 1.125rem);
  border: 1px solid var(--brand-panel-border);
  border-radius: 999px;
  background: var(--brand-panel);
  color: white;
  white-space: nowrap;
  font-size: 0.9375rem;
  transition: background-color 0.18s;
}
.download-option:disabled {
  color: #868791;
  background: #ffffff03;
  cursor: not-allowed;
}
a.download-option:is(:hover, :focus-visible) {
  background: var(--brand-device-selected);
}
.download-recommendation {
  padding: 0 0.45rem;
  border-radius: 999px;
  background: var(--brand-device-selected);
  color: var(--brand-link);
  font-size: 0.75rem;
  line-height: 1.25rem;
}
.download-requirement, .download-unsupported, .download-notes {
  color: var(--brand-note);
  font-size: 0.875rem;
}
.download-requirement {
  margin-top: 0.5rem;
}
.download-requirement, .download-unsupported {
  text-wrap: balance;
}
.download-notes {
  margin: 1.25rem 2% 0;
  display: grid;
  gap: 0.375rem;
}
@media (width < 1120px) {
  .download-option {
    font-size: 0.875rem;
    padding-inline: 0.75rem;
  }
  .download-option > svg, .download-recommendation {
    display: none;
  }
  .download-system img {
    width: 28px;
  }
}
@media (width < 800px) {
  .download-table th:first-child {
    width: 25%;
    padding-left: 0;
    text-align: center;
  }
  .download-table thead th {
    font-size: 0.8125rem;
  }
  .download-table td {
    padding: 1rem 0.25rem;
  }
  .download-system, .download-options {
    flex-direction: column;
    gap: 0.375rem;
  }
  .download-system {
    font-size: clamp(0.8125rem, 3.6vw, 1rem);
  }
  .download-option {
    width: min(100%, 12rem);
    padding-inline: 0.125rem;
    font-size: clamp(0.75rem, 3.3vw, 0.875rem);
  }
  .download-requirement, .download-unsupported {
    font-size: 0.75rem;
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
  :where(.overview:not(.switched)) .hero :where(.kicker, h1, .signature, .intro-copy, .primary, .portal-actions .guide, .deploy-hint) {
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
  .model-icons {
    display: grid;
    grid-template-columns: repeat(7, auto);
  }
  .section-title {
    font-size: min(6.65vw, 1.875rem);
  }
  .bar {
    width: calc(100% - 1rem);
    padding-inline: 10px;
  }
  .header-download {
    position: relative;
    min-height: 30px;
    padding-inline: 0.625rem;
  }
  .header-download::before {
    position: absolute;
    inset: -7px 0;
    content: '';
  }
}
@media (width < 380px) {
  .bar {
    padding-inline: 5px;
  }
  .header-download {
    margin-right: 0;
    padding-inline: 0.5rem;
    font-size: 0.75rem;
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
