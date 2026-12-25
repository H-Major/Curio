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
  FolderCode,
  FolderOpen,
  GitBranchPlus,
  List,
  Menu,
  Mic,
  MoveLeft,
  PanelLeft,
  PanelRight,
  Plus,
  Signal,
  SquarePen,
  Wifi,
} from 'lucide-vue-next';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import SidebarTitle from '@/components/layout/SidebarTitle.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import PanoramaIcon from '@/components/workspace/PanoramaIcon.vue';
import { checklist, debounce, delay, explanation, search } from './conversation';

defineEmits<{ select: [phone: boolean] }>();
const devices = [
  { label: '电脑端', phone: false, panes: ['source', 'branch'] },
  { label: '手机端', phone: true, panes: ['branch'] },
];
const flatTopics = [delay, debounce, search];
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
          9:41 <i class="absolute left-1/2 h-5 w-20 -translate-x-1/2 rounded-full bg-black"></i>
          <span class="flex items-center gap-1"
            ><Signal :size="12" /><Wifi :size="12" /><BatteryFull :size="15"
          /></span>
        </div>
        <div v-else class="sidebar">
          <div class="flex h-[var(--workspace-header-height)] items-center gap-1 pr-1 pl-2.5">
            <BrandBadge />
            <PanelLeft
              class="collapse-icon ml-auto shrink-0 text-[var(--text-secondary)]"
              :size="18"
              :stroke-width="1.75"
            />
          </div>
          <div class="row mt-1 mb-2 font-medium">
            <SquarePen :size="18" :stroke-width="1.7" />新聊天
          </div>
          <div class="row font-medium text-[var(--text-secondary)]">
            <span class="inline-flex items-center gap-1">项目<ChevronDown :size="16" /></span>
          </div>
          <div class="row font-semibold"><FolderOpen :size="18" :stroke-width="1.7" />默认项目</div>
          <div
            v-for="topic in flatTopics"
            :key="topic.id"
            class="row"
            :class="{ active: topic === delay }"
          >
            <span class="child-indent w-[18px] shrink-0"></span>
            <SidebarTitle>{{ topic.title }}</SidebarTitle>
          </div>
          <div class="row text-[var(--text-secondary)]">
            <FolderCode :size="18" :stroke-width="1.7" class="shrink-0" />
            <SidebarTitle>search-ui</SidebarTitle>
          </div>
          <div class="row mt-2.5 font-medium text-[var(--text-secondary)]">聊天</div>
          <div class="row">
            <SidebarTitle>{{ checklist.title }}</SidebarTitle>
          </div>
          <div class="row account">
            <span
              class="grid size-7 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] font-semibold text-[var(--accent-primary-foreground)]"
              >D</span
            >
            <SidebarTitle>demo@example.com</SidebarTitle>
            <Ellipsis class="shrink-0 text-[var(--text-muted)]" :size="16" />
          </div>
        </div>
        <div class="flex min-w-0 flex-1 flex-col">
          <div class="path">
            <Menu v-if="device.phone" :size="17" />
            <span v-if="!device.phone" class="ancestor"
              ><span class="truncate">{{ search.title }}</span
              ><ChevronRight class="shrink-0" :size="14"
            /></span>
            <span class="font-medium" :class="device.phone ? 'min-w-0 truncate' : 'shrink-0'">{{
              delay.title
            }}</span>
            <span class="ml-auto flex shrink-0 items-center gap-2.5 text-[var(--text-secondary)]">
              <MoveLeft :size="19" />
              <Columns2
                v-if="!device.phone"
                class="desktop-toggle text-[var(--accent-primary)]"
                :size="19"
                :stroke-width="1.75"
              />
              <List
                v-if="!device.phone"
                class="desktop-toggle"
                :size="19"
                :stroke-width="1.75"
              />
              <PanoramaIcon />
              <SquarePen v-if="device.phone" :size="18" :stroke-width="1.7" />
              <PanelRight v-if="!device.phone" :size="19" :stroke-width="1.75" />
            </span>
          </div>
          <div class="flex flex-1">
            <div v-for="pane in device.panes" :key="pane" class="thread" :class="pane">
              <template v-if="pane === 'source'">
                <p class="question">怎样减少搜索请求？</p>
                <div class="curio-prose">
                  <p>
                    <template v-for="(part, i) in explanation" :key="i">
                      <template v-if="typeof part === 'string'">{{ part }}</template>
                      <span v-else class="curio-anchor-mark">{{ part.quote }}</span>
                    </template>
                  </p>
                  <div class="curio-code-block">
                    <div class="curio-code-header">JavaScript</div>
                    <pre><code>clearTimeout(timer)
timer = setTimeout(
  search, 300
)</code></pre>
                  </div>
                </div>
              </template>
              <template v-else>
                <p
                  class="mb-2 ml-auto max-w-[85%] border-l-2 border-[var(--text-muted)]/55 pl-3 text-sm leading-relaxed text-[var(--text-secondary)]"
                >
                  {{ delay.quote }}
                </p>
                <template v-for="turn in delay.turns.slice(0, 2)" :key="turn.prompt">
                  <p class="question">{{ turn.prompt }}</p>
                  <p class="curio-prose">{{ turn.answer }}</p>
                </template>
              </template>
              <div class="flex items-center gap-4 pt-4 pb-5 text-[var(--text-secondary)]">
                <Copy :size="17" /><GitBranchPlus :size="17" /><Ellipsis :size="18" />
              </div>
              <div class="composer-surface mt-auto">
                <p v-if="device.phone" class="px-2 pt-1 pb-2">{{ delay.turns[2].prompt }}</p>
                <div class="flex items-center gap-2">
                  <Plus class="shrink-0 text-[var(--accent-primary)]" :size="20" />
                  <span v-if="!device.phone" class="placeholder truncate text-[var(--text-muted)]"
                    >输入你的问题…</span
                  >
                  <span
                    v-if="device.phone"
                    class="ml-auto inline-flex h-8 shrink-0 items-center px-1 text-[var(--text-muted)]"
                  >
                    <HarnessIcon harness="codex" :size="16" />
                  </span>
                  <span
                    v-else
                    class="harness ml-auto flex h-8 shrink-0 items-center gap-1.5 rounded-full bg-[var(--bg-subtle)] px-3 text-sm text-[var(--text-muted)]"
                  >
                    <HarnessIcon harness="codex" :size="16" />Codex
                  </span>
                  <Mic
                    :size="17"
                    class="shrink-0 text-[var(--text-secondary)]"
                  />
                  <ArrowUp
                    v-if="device.phone"
                    class="size-8 rounded-full bg-[var(--accent-primary)] p-1.5 text-[var(--accent-primary-foreground)]"
                    :stroke-width="2.5"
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
  grid-template-columns: 1fr 282px;
  align-items: end;
  gap: 32px;
  width: min(1180px, 92vw);
  position: relative;
  left: 50%;
  transform: translateX(-50%);
}
.screen {
  display: flex;
  width: 100%;
  background: var(--bg-canvas);
  color: var(--text-primary);
  line-height: 1.5;
  box-shadow: var(--brand-preview-shadow);
  overflow: hidden;
}
.desktop {
  min-height: 540px;
  border: 1px solid var(--brand-preview-border);
  border-radius: 18px;
}
.sidebar {
  display: flex;
  flex-direction: column;
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-default);
  width: 22%;
  min-width: 172px;
  padding: 0 8px 8px;
  font-size: 14px;
}
.row,
.path,
.ancestor,
.status {
  display: flex;
  align-items: center;
  gap: 8px;
}
.row {
  height: 36px;
  padding-inline: 6px;
  white-space: nowrap;
}
.active {
  border-radius: var(--radius-md);
  font-weight: 500;
  background: var(--accent-primary-soft);
}
.account {
  margin-top: auto;
  height: 44px;
}
.path {
  height: var(--workspace-header-height);
  padding: 0 20px;
}
.ancestor {
  min-width: 0;
  font-size: 14px;
  color: var(--text-secondary);
}
.thread {
  container-type: inline-size;
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 16px 14px 12px;
}
.source {
  background: color-mix(in srgb, var(--bg-sidebar) 35%, transparent);
  border-right: 1px solid var(--border-default);
}
.question {
  align-self: end;
  max-width: 85%;
  background: var(--bg-user-bubble);
  padding: 10px 16px;
  margin-bottom: 24px;
  border-radius: 22px;
}
.branch .question {
  margin-bottom: 14px;
}
.branch .curio-prose + .question {
  margin-top: 20px;
}
.composer-surface {
  padding-inline: 14px 9px;
}
@container (width < 265px) {
  .composer-surface {
    font-size: 14px;
    min-height: 0;
    padding: 8px;
  }
  .harness {
    font-size: 12px;
    padding-inline: 8px;
    gap: 4px;
  }
}
@container (width < 210px) {
  .composer-surface > div {
    flex-wrap: wrap;
  }
  .placeholder {
    order: -1;
    flex-basis: 100%;
    padding: 0.25rem 0.5rem 0;
  }
}
.phone {
  width: min(282px, 100%);
  min-height: 590px;
  flex-direction: column;
  border: 5px solid var(--brand-preview-frame);
  outline: 2px solid var(--brand-preview-outline);
  border-radius: 38px;
}
.status {
  position: relative;
  justify-content: space-between;
  padding: 11px 17px 5px 26px;
  font-size: 11px;
  font-weight: 600;
}
.phone .path {
  padding-inline: 12px;
  font-size: 13px;
  gap: 4px;
  height: 40px;
}
.phone .path :deep(svg) {
  width: 16px;
}
.phone::after {
  content: '';
  width: 84px;
  height: 3px;
  background: white;
  border-radius: 5px;
  margin: 0 auto 7px;
}
@media (max-width: 1100px) {
  .screens {
    grid-template-columns: 1fr;
    max-width: 888px;
  }
}
@media (max-width: 760px) {
  .source,
  .desktop-toggle {
    display: none;
  }
  .sidebar {
    width: 30%;
    min-width: 144px;
    max-width: 180px;
  }
  .desktop {
    min-height: 400px;
  }
}
@media (max-width: 500px) {
  .sidebar {
    width: 106px;
    min-width: 0;
    font-size: 13px;
    padding-inline: 4px;
  }
  .row {
    gap: 5px;
  }
  .collapse-icon,
  .child-indent,
  .desktop .ancestor {
    display: none;
  }
  .desktop .path {
    padding-inline: 10px;
    font-size: 14px;
  }
  .desktop .thread {
    padding: 6px 10px 12px;
  }
  .desktop .question {
    padding-inline: 9px;
  }
}
</style>
