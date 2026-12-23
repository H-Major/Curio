<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Folder,
  FolderOpen,
  GitBranch,
  PanelLeft,
  Plus,
  SquarePen,
  X,
} from 'lucide-vue-next';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import SidebarAccountMenu from '@/components/layout/SidebarAccountMenu.vue';
import SidebarTitle from '@/components/layout/SidebarTitle.vue';
import ComposerOptionsMenu from '@/components/workspace/ComposerOptionsMenu.vue';
import ComposerTools from '@/components/workspace/ComposerTools.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import type { ResponseVerbosity } from '@/types/api';
import DemoPanorama from './DemoPanorama.vue';
import DemoSettings from './DemoSettings.vue';
import DemoThread from './DemoThread.vue';
import { debounce, debounceAnchor, race, search, thread, type ExampleThread } from './conversation';
import { demoEfforts, demoHarness, harnesses } from './harnesses';

const props = defineProps<{ mobile: boolean }>();
const pinned = ref(true);
const drawer = ref(false);
const expanded = ref(true);
const showProjects = ref(true);
const showThreads = ref(true);
const dual = ref(true);
const panel = ref<'settings' | 'panorama' | 'project'>();
const closePanel = ref<HTMLButtonElement>();
watch(panel, () => closePanel.value?.focus({ preventScroll: true }), { flush: 'post' });
const sidebar = computed(() => (props.mobile ? drawer.value : pinned.value));
watch(
  () => props.mobile,
  () => {
    drawer.value = false;
  },
);

const model = ref(harnesses[0].models[0]);
const harness = computed(() => harnesses.find((item) => item.models.includes(model.value))!);
const effort = ref('medium');
const verbosity = ref<ResponseVerbosity>('balanced');
const models = computed(() =>
  harness.value.models.map((id) => ({
    id,
    label: id,
    available: true,
    supports_effort: true,
    efforts: demoEfforts,
  })),
);
function changeHarness(id: string) {
  if (id !== harness.value.icon_key) model.value = demoHarness(id).models[0];
}

// The guided demo keeps one independent example in each group.
function example() {
  return {
    root: thread('search', search, model.value),
    children: [thread('debounce', debounce, model.value, debounceAnchor)],
  };
}
const project = ref(example());
const chat = ref(example());
const hasChat = ref(false);
const standalone = ref(false);
const conversation = computed(() => (standalone.value ? chat.value : project.value));
const root = computed(() => conversation.value.root);
const children = computed(() => conversation.value.children);
const current = ref(children.value[0]);
const composing = ref(false);
const filled = ref(false);
const toolsOpen = ref(false);
const child = computed(() => !!current.value.anchor);
const path = computed(() => {
  if (!child.value) return composing.value ? [] : [root.value.node];
  return composing.value ? [root.value.node] : [root.value.node, current.value.node];
});
const branches = computed(() => children.value.map((item) => item.node));
const prompt = computed(() =>
  composing.value ? current.value.content.prompt : current.value.content.next.prompt,
);

function select(item: ExampleThread, draft = false, inChat = standalone.value) {
  standalone.value = inChat;
  current.value = item;
  composing.value = draft;
  filled.value = draft;
  toolsOpen.value = false;
  model.value = item.followUpModel ?? item.model;
  panel.value = undefined;
  drawer.value = false;
  if (item.anchor && !inChat) expanded.value = true;
}
function selectBranch(id: string) {
  select(children.value.find((item) => item.node.id === id) ?? root.value);
}
function branch(quote: string) {
  select(thread('race', race, model.value, quote), true);
}
function send() {
  toolsOpen.value = false;
  if (!composing.value) {
    current.value.followUpModel = model.value;
    filled.value = false;
    return;
  }
  current.value.model = model.value;
  if (child.value) {
    // Replaying the guided question keeps a single entry in the example sidebar.
    conversation.value.children = [children.value[0], current.value];
  } else {
    if (standalone.value) hasChat.value = true;
    conversation.value.root = current.value;
  }
  select(current.value);
}
function showSettings() {
  toolsOpen.value = false;
  drawer.value = false;
  panel.value = 'settings';
}
</script>

<template>
  <div
    class="workspace relative flex min-h-0 flex-1"
    :class="{ mobile }"
    @keydown.esc="
      panel = undefined;
      drawer = false;
    "
  >
    <div v-if="drawer" class="absolute inset-0 z-10 bg-black/50" @click="drawer = false"></div>
    <aside v-if="sidebar" :class="{ drawer }" aria-label="示例会话" :inert="!!panel">
      <div class="mb-1 flex h-[var(--workspace-header-height)] items-center justify-between pl-2">
        <BrandBadge />
        <button
          class="icon"
          aria-label="收起侧栏"
          @click="mobile ? (drawer = false) : (pinned = false)"
        >
          <component :is="mobile ? X : PanelLeft" :size="19" />
        </button>
      </div>
      <button
        class="row mb-2"
        :aria-pressed="standalone && composing && !child"
        @click="select(thread('search', { ...search, title: '给搜索框加防抖' }, model), true, true)"
      >
        <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />新聊天
      </button>
      <div class="sidebar-row flex items-center text-[var(--text-secondary)]">
        <button
          class="row min-w-0 flex-1"
          :aria-expanded="showProjects"
          @click="showProjects = !showProjects"
        >
          <span class="inline-flex items-center gap-1">
            项目
            <component
              :is="showProjects ? ChevronDown : ChevronRight"
              :size="16"
              aria-hidden="true"
            />
          </span>
        </button>
        <button class="sidebar-action" aria-label="新建项目" @click="panel = 'project'">
          <Plus :size="18" />
        </button>
      </div>
      <div class="min-h-0 overflow-y-auto">
        <template v-if="showProjects">
          <div class="sidebar-row flex items-center">
            <button
              class="row min-w-0 flex-1"
              :aria-expanded="showThreads"
              @click="showThreads = !showThreads"
            >
              <component
                :is="showThreads ? FolderOpen : Folder"
                :size="18"
                :stroke-width="1.7"
                class="shrink-0"
                aria-hidden="true"
              />
              <SidebarTitle>默认项目</SidebarTitle>
            </button>
            <button
              class="sidebar-action"
              aria-label="在默认项目中新建会话"
              @click="
                showThreads = true;
                select(thread('search', search, model), true, false);
              "
            >
              <Plus :size="17" />
            </button>
          </div>
          <div v-if="showThreads">
            <div
              class="flex items-center rounded-[10px]"
              :class="{ active: !standalone && !child && !composing }"
            >
              <button class="row min-w-0 flex-1" @click="select(project.root, false, false)">
                <span class="w-[18px] shrink-0" aria-hidden="true" />
                <SidebarTitle>{{ project.root.node.title }}</SidebarTitle>
              </button>
              <button
                class="grid size-8 place-items-center"
                aria-label="显示下级分支"
                :aria-expanded="expanded"
                @click="expanded = !expanded"
              >
                <component :is="expanded ? ChevronDown : ChevronRight" :size="15" />
              </button>
            </div>
            <div v-if="expanded" class="pl-4">
              <button
                v-for="item in project.children"
                :key="item.node.id"
                class="row"
                :aria-pressed="!standalone && !composing && item.node.id === current.node.id"
                @click="select(item, false, false)"
              >
                <span class="size-1.5 rounded-full bg-white/40"></span>
                <SidebarTitle>{{ item.node.title }}</SidebarTitle>
              </button>
              <div v-if="!standalone && composing && child" class="row active">
                <GitBranch :size="15" />新建分支
              </div>
            </div>
          </div>
        </template>
        <h3 class="mt-2 flex h-9 items-center px-2 text-[var(--text-secondary)]">聊天</h3>
        <button
          v-if="hasChat"
          class="row"
          :aria-pressed="standalone && !composing && !child"
          @click="select(chat.root, false, true)"
        >
          <SidebarTitle>{{ chat.root.node.title }}</SidebarTitle>
        </button>
        <div v-if="standalone && hasChat && (child || !composing)" class="pl-4">
          <button
            v-for="item in chat.children"
            :key="item.node.id"
            class="row"
            :aria-pressed="!composing && item.node.id === current.node.id"
            @click="select(item)"
          >
            <span class="size-1.5 rounded-full bg-white/40"></span>
            <SidebarTitle>{{ item.node.title }}</SidebarTitle>
          </button>
          <div v-if="composing && child" class="row active"><GitBranch :size="15" />新建分支</div>
        </div>
      </div>
      <div class="mt-auto flex">
        <SidebarAccountMenu email="demo@example.com" @open-settings="showSettings" />
      </div>
    </aside>

    <div class="flex min-w-0 flex-1 flex-col" :inert="drawer || !!panel">
      <WorkspaceHeader
        :ancestor-path="path"
        :children-map="{ search: branches }"
        :is-mobile="mobile"
        :is-sidebar-collapsed="!pinned"
        :hide-view-mode-toggle="mobile"
        :view-mode="dual ? 'dual' : 'single'"
        :composing-child="composing && child"
        :parent-anchor="current.anchor"
        :can-open-panorama="path.length > 0"
        @update:view-mode="dual = $event === 'dual'"
        @open-sidebar="mobile ? (drawer = true) : (pinned = true)"
        @jump-parent="select(root)"
        @select-branch="selectBranch"
        @open-panorama="panel = 'panorama'"
      />
      <div class="flex min-h-0 flex-1">
        <DemoThread
          v-if="child && dual && !mobile"
          :thread="root"
          :readonly="composing"
          @branch="branch"
          @open-debounce="selectBranch('debounce')"
          class="min-w-0 border-r border-[var(--border-default)]"
        />
        <div class="flex min-w-0 flex-1 flex-col">
          <DemoThread
            v-if="!composing"
            :key="current.node.id"
            :thread="current"
            @branch="branch"
            @open-debounce="selectBranch('debounce')"
            @parent="select(root)"
          />
          <FirstQuestionLayout :centered="composing" :anchor="current.anchor" :compact="mobile">
            <div class="mx-4 mb-4">
              <div class="composer-surface mx-auto max-w-[var(--reading-max-width)]">
                <p
                  v-if="composing || model !== (current.followUpModel ?? current.model)"
                  class="px-2 pt-1 pb-2 text-xs text-[var(--text-secondary)]"
                  role="status"
                >
                  {{ harness.display_name }} · {{ model }}
                </p>
                <p v-if="filled" class="px-2 pt-1 pb-2">{{ prompt }}</p>
                <div class="flex items-center gap-2">
                  <ComposerTools
                    v-model:open="toolsOpen"
                    disabled
                    attach-hint="预览不支持上传附件"
                  />
                  <button
                    v-if="!composing && current.followUpModel"
                    class="flex-1 truncate text-left text-sm text-[var(--text-muted)]"
                    @click="child ? select(root) : branch(search.answer)"
                  >
                    {{ child ? '回到原对话' : '从回答新建分支' }}
                  </button>
                  <button
                    v-else-if="!filled"
                    class="flex-1 truncate text-left text-[var(--text-muted)]"
                    aria-label="填入示例追问"
                    @click="filled = true"
                  >
                    输入你的问题…
                  </button>
                  <span v-else class="flex-1"></span>
                  <ComposerOptionsMenu
                    v-if="composing || !filled"
                    v-model:model="model"
                    v-model:effort="effort"
                    v-model:verbosity="verbosity"
                    initialized
                    can-change-harness
                    :disabled="false"
                    :saving="false"
                    :harness-id="harness.icon_key"
                    :harness-ids="harnesses.map((item) => item.icon_key)"
                    :harness-label="(id) => demoHarness(id).display_name"
                    :harness-icon-key="(id) => demoHarness(id).icon_key"
                    :models="models"
                    @update:harness-id="changeHarness"
                  />
                  <button
                    v-if="filled"
                    class="grid size-9 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] hover:bg-[var(--accent-primary-hover)]"
                    aria-label="发送示例问题"
                    @click="send"
                  >
                    <ArrowUp :size="19" />
                  </button>
                </div>
              </div>
            </div>
          </FirstQuestionLayout>
        </div>
      </div>
    </div>

    <DemoSettings
      v-if="panel === 'settings'"
      v-model:verbosity="verbosity"
      :mobile="mobile"
      @back="panel = undefined"
    />
    <DemoPanorama
      v-else-if="panel === 'panorama'"
      :root="root.node"
      :branches="branches"
      :current-id="path.at(-1)?.id"
      @select="selectBranch"
      @close="panel = undefined"
    />
    <div
      v-else-if="panel === 'project'"
      class="absolute inset-0 z-20 grid place-items-center bg-black/40 p-4"
      @click.self="panel = undefined"
    >
      <section
        class="min-h-0 max-h-full w-full max-w-80 overflow-y-auto rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 text-sm shadow-lg"
        role="dialog"
        aria-labelledby="panel-title"
      >
        <div class="mb-2 flex items-center justify-between pl-2">
          <h3 id="panel-title" class="font-medium">新建项目</h3>
          <button ref="closePanel" class="icon" aria-label="关闭" @click="panel = undefined">
            <X :size="18" />
          </button>
        </div>
        <p class="px-2 pb-3 text-[var(--text-secondary)]">
          预览中只展示默认项目。进入工作区后即可创建自己的项目。
        </p>
        <a class="row active" href="/app">进入工作区</a>
      </section>
    </div>
  </div>
</template>

<style scoped>
aside {
  width: min(260px, 34%);
  padding: 0 8px 12px;
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-default);
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 14px;
}
.drawer {
  position: absolute;
  z-index: 11;
  inset: 0 auto 0 0;
  width: min(85%, 260px);
}
button:not(:disabled) {
  cursor: pointer;
}
.row,
.icon {
  display: flex;
  min-height: 36px;
  align-items: center;
  border-radius: var(--radius-md);
}
.row {
  width: 100%;
  gap: 10px;
  padding-inline: 8px;
  text-align: left;
}
.icon {
  justify-content: center;
  width: 36px;
  flex-shrink: 0;
  border-radius: 50%;
}
.row:hover,
.icon:hover {
  background-color: var(--bg-subtle);
  color: white;
}
.row[aria-pressed='true'],
.active {
  background: var(--accent-primary-soft);
}
.mobile :deep(header) {
  padding-inline: 8px;
  gap: 4px;
}
.mobile :deep(nav > button) {
  font-size: 14px;
  padding-inline: 0;
}
</style>
