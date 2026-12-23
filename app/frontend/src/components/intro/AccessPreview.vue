<script setup lang="ts">
import {
  ArrowUp,
  ArrowUpRight,
  BatteryFull,
  ChevronDown,
  ChevronRight,
  Columns2,
  Copy,
  Ellipsis,
  FolderOpen,
  GitBranchPlus,
  Menu,
  MoveLeft,
  PanelLeft,
  Plus,
  Square,
  SquarePen,
  Wifi,
} from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import PanoramaIcon from '@/components/workspace/PanoramaIcon.vue';

defineEmits<{ select: [phone: boolean] }>();
const devices = [
  { label: '电脑端', phone: false },
  { label: '手机端', phone: true },
];
</script>

<template>
  <div class="screens mt-9">
    <a
      v-for="device in devices"
      :key="device.label"
      href="#preview"
      class="grid min-w-0 justify-items-center gap-5 text-zinc-300 hover:text-white"
      @click="$emit('select', device.phone)"
    >
      <div class="screen" :class="device.phone ? 'phone' : 'desktop'" aria-hidden="true">
        <div v-if="device.phone" class="status">
          9:41 <i class="h-4 w-16 rounded-full bg-black"></i>
          <span class="flex items-center gap-1"><Wifi :size="13" /><BatteryFull :size="15" /></span>
        </div>
        <div v-else class="sidebar">
          <div class="mb-3 font-semibold">
            <img src="/favicon.svg" width="23" height="23" alt="" />Curio
            <PanelLeft class="ml-auto" :size="16" />
          </div>
          <div><SquarePen :size="15" />新聊天</div>
          <div><span class="inline-flex items-center gap-1">项目<ChevronDown :size="14" /></span></div>
          <div class="whitespace-nowrap"><FolderOpen class="shrink-0" :size="15" />默认项目</div>
          <div><span class="w-[15px] shrink-0"></span>优化搜索</div>
          <div class="active"><span class="size-1.5 rounded-full bg-white/40"></span>请求竞态</div>
          <div>聊天</div>
          <div>学习计划</div>
          <div class="mt-auto">
            <span
              class="grid size-6 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] text-xs font-semibold text-[var(--accent-primary-foreground)]"
            >
              D
            </span>
            <span class="flex-1 truncate">demo@example.com</span>
            <Ellipsis class="shrink-0" :size="16" />
          </div>
        </div>
        <div class="flex min-w-0 flex-1 flex-col">
          <div class="path">
            <Menu v-if="device.phone" :size="17" />
            <span v-else class="ancestor">优化搜索 <ChevronRight :size="15" /></span>
            <span class="truncate">请求竞态</span>
            <span class="ml-auto flex shrink-0 items-center gap-2 text-[var(--text-secondary)]">
              <MoveLeft :size="18" />
              <span v-if="!device.phone" class="mode">
                <Square :size="14" /><Columns2
                  class="size-7 rounded-full bg-[var(--accent-primary)] p-1.5 text-[var(--accent-primary-foreground)]"
                />
              </span>
              <PanoramaIcon class="h-4 w-5" />
            </span>
          </div>
          <div class="flex flex-1">
            <div v-if="!device.phone" class="thread source">
              <p class="question">怎样减少搜索请求？</p>
              <p>
                给搜索框加上<span class="curio-anchor-mark">防抖</span>。停止输入 300
                毫秒后，再发起搜索。
              </p>
              <pre
                class="rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 text-sm leading-relaxed"
              ><code>clearTimeout(timer)
timer = setTimeout(
  search, 300
)</code></pre>
            </div>
            <div class="thread">
              <p class="border-l-2 border-zinc-500 pl-3 text-sm text-zinc-400">
                停止输入 300 毫秒后，再发起搜索。
              </p>
              <p class="question">旧请求更晚返回呢？</p>
              <p>只显示最新的搜索结果。也可以在每次输入时取消上一次请求。</p>
              <div class="flex gap-4 text-[var(--text-secondary)]">
                <Copy :size="16" /><GitBranchPlus :size="16" /><Ellipsis :size="17" />
              </div>
              <div class="composer">
                <p v-if="device.phone" class="px-2 pt-1 pb-2">怎么取消请求？</p>
                <div class="flex items-center gap-2">
                  <Plus class="shrink-0 text-[var(--accent-primary)]" :size="19" />
                  <span v-if="!device.phone" class="truncate text-zinc-400">输入你的问题…</span>
                  <span
                    v-if="!device.phone"
                    class="ml-auto flex shrink-0 items-center gap-1.5 rounded-full bg-[var(--bg-subtle)] px-2.5 py-1.5 text-xs text-[var(--text-muted)]"
                  >
                    <HarnessIcon harness="codex" :size="14" />Codex
                  </span>
                  <ArrowUp
                    v-if="device.phone"
                    class="ml-auto size-7 rounded-full bg-[var(--accent-primary)] p-1 text-[var(--accent-primary-foreground)]"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <span class="inline-flex items-center gap-1"
        >体验{{ device.label }} <ArrowUpRight :size="16"
      /></span>
    </a>
  </div>
</template>

<style scoped>
.screens {
  display: grid;
  grid-template-columns: 1fr 230px;
  align-items: end;
  gap: 36px;
  width: min(1040px, 92vw);
  position: relative;
  left: 50%;
  transform: translateX(-50%);
}
.screen {
  display: flex;
  width: 100%;
  background: var(--bg-canvas);
  color: var(--text-primary);
  line-height: 1.55;
  box-shadow: var(--brand-preview-shadow);
  overflow: hidden;
}
.desktop {
  min-height: 452px;
  border: 1px solid var(--brand-preview-border);
  border-radius: 18px;
  font-size: 17px;
}
.sidebar {
  display: flex;
  flex-direction: column;
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-default);
  width: 21%;
  padding: 9px;
  font-size: 14px;
}
.sidebar div,
.path,
.ancestor,
.mode,
.status {
  display: flex;
  align-items: center;
  gap: 8px;
}
.sidebar div {
  padding: 8px 6px;
}
.sidebar div:first-child {
  font-size: 17px;
}
.sidebar .active {
  margin-left: 12px;
  border-radius: 9px;
  background: var(--accent-primary-soft);
}
.path {
  padding: 12px 16px;
  font-size: 15px;
}
.ancestor {
  color: var(--text-secondary);
}
.mode {
  border-radius: 50px;
  padding: 2px 2px 2px 9px;
  background: var(--bg-subtle);
}
.thread {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 12px 16px 16px;
}
.source {
  border-right: 1px solid var(--border-default);
}
.question {
  align-self: end;
  background: var(--bg-user-bubble);
  padding: 8px 13px;
  border-radius: 18px;
}
.composer {
  margin-top: auto;
  padding: 9px 10px;
  border-radius: 23px;
  font-size: 15px;
  background: var(--bg-surface);
  box-shadow: var(--shadow-composer);
}
.phone {
  width: 230px;
  min-height: 481px;
  flex-direction: column;
  border: 5px solid var(--brand-preview-frame);
  outline: 2px solid var(--brand-preview-outline);
  border-radius: 36px;
}
.status {
  justify-content: space-between;
  padding: 10px 18px 0 23px;
  font-size: 11px;
  font-weight: 600;
}
.phone::after {
  content: '';
  width: 78px;
  height: 3px;
  background: white;
  border-radius: 5px;
  margin: 0 auto 7px;
}
.phone .thread {
  padding: 6px 12px 10px;
  gap: 13px;
}
.phone .question {
  padding-inline: 10px;
}
@media (max-width: 1030px) {
  .screens {
    grid-template-columns: 1fr;
    max-width: 768px;
  }
}
@media (max-width: 735px) {
  .source,
  .mode {
    display: none;
  }
  .sidebar {
    width: 30%;
    max-width: 160px;
  }
  .desktop {
    font-size: 16px;
    min-height: 400px;
  }
}
@media (max-width: 460px) {
  .sidebar {
    width: 106px;
    font-size: 13px;
    padding: 6px 4px;
  }
  .sidebar div {
    gap: 5px;
  }
  .sidebar div:first-child {
    font-size: 15px;
  }
  .sidebar div:first-child svg,
  .ancestor {
    display: none;
  }
  .sidebar .active {
    margin-left: 4px;
  }
  .desktop .thread {
    padding: 6px 10px 12px;
    gap: 12px;
  }
  .desktop .composer {
    font-size: 13px;
    padding-inline: 6px;
  }
  .desktop .question {
    padding-inline: 9px;
  }
}
</style>
