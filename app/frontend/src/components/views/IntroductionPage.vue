<script setup lang="ts">
import { ref } from 'vue';
import { ArrowDown, ArrowUp, ArrowUpRight, GitBranch, Plus } from 'lucide-vue-next';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import { workspacePath } from '@/router';
import tree from '@/assets/curio-tree.webp';

const branches = [
  {
    topic: '光影',
    question: '怎么把树影拍得有意思？',
    answer:
      '傍晚去找一面浅色的墙，让树留在画面外。等风吹动叶子，拍下墙上忽明忽暗的影子。再退几步，把投下树影的那棵树也拍进来。',
  },
  {
    topic: '尺度',
    question: '怎么让人感受到树有多大？',
    answer:
      '退到能拍下整棵树的位置，等一个人走到树下。让人的轮廓落在明亮的背景上，和树干稍微错开，大小对比就很清楚了。',
  },
  {
    topic: '时间',
    question: '只有一天，也能拍出时间的变化吗？',
    answer:
      '选一根向外伸展的树枝，固定机位，分别在清晨、正午和日落时拍一张。把三张照片并排放在一起，看看树影怎样挪过地面。',
  },
];
const selected = ref(branches[0]);

const questions = [
  {
    title: '什么时候适合新建分支？',
    answer:
      '想顺着回答中的某句话追问时，选中它就可以新建分支。也可以从整条回答出发。每个分支都有自己的对话记录，在一个分支里的追问不会混进其他分支。',
  },
  {
    title: '分支多了，怎么找回原来的思路？',
    answer:
      '在侧栏的对话树里切换分支，或打开全景图查看它们之间的关系。想对照原文时，打开双栏视图，就能一边读上级对话，一边继续提问。',
  },
  {
    title: '可以使用哪些 AI 服务？',
    answer:
      'Curio 支持 Codex、OpenCode、Antigravity 和 DeepSeek Harness。登录后，在设置里用自己的账号或 API Key 连接管理员已启用的服务。新建分支时也可以换用其他模型。',
  },
  {
    title: '如何获得账号？',
    answer:
      '自己部署时，首次在服务电脑上点击「登录 / 注册」，用启动时显示的初始化码创建管理员账号即可。加入他人的站点时，请向管理员索取邀请码，在登录页选择注册。每个人都有独立的工作区。',
  },
];
</script>

<template>
  <div id="overview" class="overview">
    <header class="sticky top-0 z-10 bg-white/95 backdrop-blur-md">
      <div class="mx-auto flex h-17 max-w-400 items-center justify-between px-5 sm:px-9">
        <a href="#overview" aria-label="Curio 首页"><BrandBadge /></a>
        <nav
          class="absolute left-1/2 hidden -translate-x-1/2 gap-9 text-sm md:flex"
          aria-label="页内导航"
        >
          <a href="#overview">产品介绍</a>
          <a href="#examples">对话示例</a>
          <a href="#faq">常见问题</a>
        </nav>
        <a :href="workspacePath" class="action bg-neutral-100 hover:bg-neutral-200">
          登录 / 注册 <ArrowUpRight :size="16" aria-hidden="true" />
        </a>
      </div>
    </header>

    <main>
      <section class="hero mx-auto text-center" aria-labelledby="intro-title">
        <h1 id="intro-title" class="font-semibold tracking-tight">让对话像树一样生长</h1>
        <p class="mt-5 text-base leading-relaxed text-neutral-600 sm:text-lg">
          Curio 是一款树状 AI 工作台。<wbr />从任意回答开出分支，探索不同思路，随时回到主线。
        </p>
        <div class="mt-7 flex items-center justify-center gap-5 sm:gap-7">
          <a :href="workspacePath" class="action primary">
            开始使用 Curio <ArrowUpRight :size="17" aria-hidden="true" />
          </a>
          <a href="#examples" class="inline-flex items-center gap-1 py-3 text-sm font-medium">
            查看示例 <ArrowDown :size="16" aria-hidden="true" />
          </a>
        </div>
        <img
          :src="tree"
          alt="山丘上的大树枝繁叶茂，一条条小径通向远方"
          width="2041"
          height="770"
          fetchpriority="high"
          class="mt-12 w-full rounded-2xl object-cover sm:mt-15"
        />
      </section>

      <section id="examples" class="reading" aria-labelledby="example-title">
        <h2 id="example-title">一个问题，三种追问</h2>
        <p class="mt-4 leading-relaxed text-neutral-600">
          比如，你想给一棵树拍照。选一个感兴趣的方向，看看对话如何从同一条回答分开。
        </p>
        <div class="mt-9">
          <p class="bubble">想拍一组以树为主题的照片，有什么思路？</p>
          <p class="mt-5">
            试着从光影、尺度和时间入手。你可以拍树投下的影子、树下经过的人，或是同一棵树在不同时刻的样子。
          </p>
          <div class="my-6 flex gap-2" role="group" aria-label="选择示例分支">
            <button
              v-for="branch in branches"
              :key="branch.topic"
              type="button"
              class="branch"
              :aria-pressed="selected.topic === branch.topic"
              @click="selected = branch"
            >
              <GitBranch :size="16" aria-hidden="true" />{{ branch.topic }}
            </button>
          </div>
          <div
            class="border-l-2 border-emerald-700/30 pl-5 sm:pl-8"
            aria-live="polite"
            aria-atomic="true"
          >
            <p class="bubble">{{ selected.question }}</p>
            <p class="mt-5">{{ selected.answer }}</p>
          </div>
        </div>
      </section>

      <section id="faq" class="reading" aria-labelledby="faq-title">
        <h2 id="faq-title" class="mb-7">常见问题</h2>
        <details
          v-for="item in questions"
          :key="item.title"
          class="group border-b first-of-type:border-t"
        >
          <summary class="flex cursor-pointer items-center justify-between gap-6 py-5 font-medium">
            {{ item.title }}
            <Plus class="shrink-0 group-open:rotate-45" :size="20" aria-hidden="true" />
          </summary>
          <p class="pb-6 text-neutral-600">{{ item.answer }}</p>
        </details>
      </section>
    </main>

    <footer class="reading flex items-center justify-between pb-12 text-sm">
      <a :href="workspacePath" class="action primary">
        开始使用 Curio <ArrowUpRight :size="17" aria-hidden="true" />
      </a>
      <a href="#overview" class="inline-flex items-center gap-1 py-3">
        回到顶部 <ArrowUp :size="16" aria-hidden="true" />
      </a>
    </footer>
  </div>
</template>

<style scoped>
.overview {
  padding-bottom: env(safe-area-inset-bottom);
}
.hero {
  width: min(1120px, 92%);
  padding-top: clamp(3.5rem, 9vh, 7.5rem);
}
h1 {
  font-size: clamp(1.875rem, 6vw, 4.25rem);
  line-height: 1.18;
}
.hero img {
  min-height: 260px;
}
.reading {
  width: min(680px, 88%);
  margin: clamp(5rem, 9vw, 8rem) auto 0;
  line-height: 1.8;
  scroll-margin-top: 6rem;
}
h2 {
  font-size: clamp(1.6rem, 4vw, 2.25rem);
  font-weight: 600;
  letter-spacing: -0.03em;
  line-height: 1.3;
}
.action,
.branch {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0 1rem;
  min-height: 2.5rem;
  border-radius: 999px;
  font-size: 0.875rem;
  font-weight: 500;
  transition: background-color 150ms;
}
.primary {
  min-height: 2.875rem;
  padding: 0 1.25rem;
  background: #111;
  color: white;
}
.primary:hover {
  background: #333;
}
nav a:hover,
a:not(.action):hover {
  color: var(--text-secondary);
}
.bubble {
  width: fit-content;
  max-width: 85%;
  margin-left: auto;
  padding: 0.625rem 1rem;
  border-radius: 1.25rem;
  background: var(--bg-user-bubble);
}
.branch {
  border: 1px solid var(--border-default);
  cursor: pointer;
}
.branch:hover {
  background: var(--bg-sidebar);
}
.branch[aria-pressed='true'] {
  color: #19563a;
  border-color: transparent;
  background: var(--status-success-soft);
}
summary::-webkit-details-marker {
  display: none;
}
@media (max-width: 639px) {
  h1 {
    font-size: 9vw;
  }
  .hero p {
    max-width: 24em;
    margin-inline: auto;
    text-wrap: balance;
  }
  .branch {
    padding: 0 0.75rem;
  }
}
</style>
