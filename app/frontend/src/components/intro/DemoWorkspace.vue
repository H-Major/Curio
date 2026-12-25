<script setup lang="ts">
import { computed, provide, ref, toRef, watch } from 'vue';
import {
  ChevronDown,
  ChevronRight,
  Folder,
  FolderOpen,
  PanelLeft,
  PanelLeftClose,
  Plus,
  SquarePen,
  X,
} from 'lucide-vue-next';
import IntroAction from './IntroAction.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import SidebarAccountMenu from '@/components/layout/SidebarAccountMenu.vue';
import SidebarTitle from '@/components/layout/SidebarTitle.vue';
import SidebarTrigger from '@/components/layout/SidebarTrigger.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import MobileNewChatButton from '@/components/workspace/MobileNewChatButton.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { CHATS } from '@/engine/catalog';
import type { ResponseVerbosity } from '@/types/api';
import DemoComposer from './DemoComposer.vue';
import DemoPanorama from './DemoPanorama.vue';
import DemoSettings from './DemoSettings.vue';
import DemoThread from './DemoThread.vue';
import {
  checklist,
  debounce,
  delay,
  race,
  search,
  thread,
  type ExampleThread,
  type ExampleTree,
} from './conversation';
import { demoHarnesses } from './harnesses';

const props = defineProps<{ mobile: boolean }>();
const pinned = ref(true);
const drawer = ref(false);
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

const defaultModel = demoHarnesses[0].models[0].id;
const verbosity = ref<ResponseVerbosity>('balanced');

const trees = ref<ExampleTree[]>([
  {
    standalone: false,
    root: thread(search, defaultModel, 1),
    children: [debounce, delay].map((topic) => thread(topic, defaultModel, 2, topic.quote)),
    expanded: true,
  },
  { standalone: true, root: thread(checklist, defaultModel, 2), children: [], expanded: true },
]);
const groups = computed(() =>
  [false, true].map((standalone) => ({
    standalone,
    trees: trees.value.filter((tree) => tree.standalone === standalone),
  })),
);
const conversation = ref(trees.value[0]);
const standalone = computed(() => conversation.value.standalone);
// 复用会话顶栏的手机入口，所有操作都留在示例数据内。
provide('workspaceActions', {
  isMobile: toRef(props, 'mobile'),
  newSessionProject: computed(() => (standalone.value ? CHATS : 'default')),
  createTree: (projectId: string) => start(projectId === CHATS),
});
const root = computed(() => conversation.value.root);
const children = computed(() => conversation.value.children);
const current = ref(children.value[0]);
const composing = computed(() => !current.value.history.length);
const child = computed(() => !!current.value.anchor);
const path = computed(() => {
  if (!child.value) return composing.value ? [] : [root.value.node];
  return composing.value ? [root.value.node] : [root.value.node, current.value.node];
});
const branches = computed(() => children.value.map((item) => item.node));
const split = computed(() => child.value && dual.value && !props.mobile);
const panes = computed(() => (split.value ? [root.value, current.value] : [current.value]));

function composerAction(item: ExampleThread) {
  if (item.remaining.length) item.draft.filled = true;
  else if (item.anchor) select(root.value);
  else branch(item.history[0].answer);
}

function start(standalone: boolean) {
  const id = standalone ? 'new-chat' : 'new-session';
  const item = thread({ ...search, id, title: '给搜索框加防抖' }, current.value.draft.model);
  if (!standalone) showThreads.value = true;
  select(item, { root: item, standalone, children: [], expanded: true });
}

function select(item: ExampleThread, tree = conversation.value) {
  conversation.value = tree;
  current.value = item;
  panel.value = undefined;
  drawer.value = false;
  if (item.anchor) tree.expanded = true;
}
function selectBranch(id: string) {
  select(children.value.find((item) => item.node.id === id) ?? root.value);
}
// 从「多端访问」进入时接上图中的问题。访客已操作过的对话和草稿优先。
const interacted = ref(false);
function openAccessExample(mobile: boolean) {
  if (interacted.value) return;
  selectBranch(delay.id);
  if (mobile) current.value.draft.filled = true;
}
defineExpose({ openAccessExample });

function branch(quote: string) {
  select(thread(race, root.value.draft.model, 0, quote, root.value.node.id));
}
function send(item: ExampleThread) {
  const turn = item.remaining.shift();
  if (!turn) return;
  item.draft.filled = false;
  item.history.push({ ...turn, model: item.draft.model });
  if (item.history.length > 1) return;

  if (item.anchor) {
    // Replaying a guided branch replaces only its own example.
    conversation.value.children = [
      ...children.value.filter((other) => other.node.id !== item.node.id),
      item,
    ];
  } else {
    // Keep the original examples when the visitor tries a new chat or project session.
    trees.value = [
      conversation.value,
      ...trees.value.filter((tree) => tree.root.node.id !== item.node.id),
    ];
  }
}
function openSidebar() {
  if (props.mobile) drawer.value = true;
  else pinned.value = true;
}
function showSettings() {
  drawer.value = false;
  panel.value = 'settings';
}
</script>

<template>
  <div
    class="workspace relative flex min-h-0 flex-1 bg-[var(--bg-canvas)] text-[var(--text-primary)]"
    :class="{ mobile }"
    @click.capture="interacted = true"
    @contextmenu.capture="interacted = true"
    @keydown.capture="interacted = true"
    @keydown.esc="
      panel = undefined;
      drawer = false;
    "
  >
    <div
      v-if="drawer"
      class="absolute inset-0 z-10 bg-[var(--overlay-backdrop)]"
      @click="drawer = false"
    ></div>
    <aside
      v-if="sidebar"
      :data-sidebar-drawer="drawer ? '' : undefined"
      aria-label="示例会话"
      :inert="!!panel"
    >
      <div
        class="flex h-[var(--workspace-header-height)] shrink-0 items-center justify-between pr-2 pl-4"
      >
        <BrandBadge />
        <button
          class="icon"
          :aria-label="drawer ? '关闭侧栏' : '收起侧栏'"
          @click="mobile ? (drawer = false) : (pinned = false)"
        >
          <component
            :is="drawer ? PanelLeftClose : PanelLeft"
            :size="drawer ? 18 : 20"
            :stroke-width="1.75"
          />
        </button>
      </div>
      <div class="sidebar-navigation flex min-h-0 flex-1 flex-col px-2 pt-1 text-sm">
        <button
          class="sidebar-new-chat row mb-2 font-medium"
          :aria-pressed="standalone && composing && !child"
          @click="start(true)"
        >
          <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />新聊天
        </button>
        <div class="sidebar-row flex items-center font-medium text-[var(--text-secondary)]">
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
          <template v-for="group in groups" :key="String(group.standalone)">
            <h3
              v-if="group.standalone"
              class="mt-2.5 flex h-9 items-center pl-1.5 font-medium text-[var(--text-secondary)]"
            >
              聊天
            </h3>
            <div v-else-if="showProjects" class="sidebar-row flex items-center">
              <button
                class="row min-w-0 flex-1"
                :class="{ 'font-semibold': !standalone }"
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
                @click="start(false)"
              >
                <Plus :size="17" />
              </button>
            </div>
            <div v-if="group.standalone || (showProjects && showThreads)" class="space-y-0.5">
              <div v-for="tree in group.trees" :key="tree.root.node.id">
                <div
                  class="flex items-center rounded-[var(--radius-md)]"
                  :class="{ active: tree.root === current }"
                >
                  <button class="row min-w-0 flex-1" @click="select(tree.root, tree)">
                    <span v-if="!tree.standalone" class="w-[18px] shrink-0" aria-hidden="true" />
                    <SidebarTitle>{{ tree.root.node.title }}</SidebarTitle>
                  </button>
                  <button
                    v-if="
                      !tree.standalone &&
                      (tree.children.length || (tree === conversation && composing && child))
                    "
                    class="mr-1 grid size-5 place-items-center text-[var(--text-muted)]"
                    :aria-label="tree.expanded ? '折叠下级分支' : '展开下级分支'"
                    :aria-expanded="tree.expanded"
                    @click="tree.expanded = !tree.expanded"
                  >
                    <component
                      :is="tree.expanded ? ChevronDown : ChevronRight"
                      :size="16"
                      :stroke-width="1.75"
                    />
                  </button>
                </div>
                <div v-if="tree.expanded" class="mt-0.5 space-y-0.5">
                  <div v-if="tree === conversation && composing && child" class="row branch active">
                    <span class="draft"></span>新建分支
                  </div>
                  <button
                    v-for="item in tree.children"
                    :key="item.node.id"
                    class="row branch"
                    :aria-pressed="item === current"
                    @click="select(item, tree)"
                  >
                    <span class="dot" aria-hidden="true"></span>
                    <SidebarTitle>{{ item.node.title }}</SidebarTitle>
                  </button>
                </div>
              </div>
            </div>
          </template>
        </div>
      </div>
      <div class="flex shrink-0 px-2 pt-2.5 pb-2">
        <SidebarAccountMenu :mobile="mobile" email="demo@example.com" @open-settings="showSettings" />
      </div>
    </aside>

    <div class="flex min-w-0 flex-1 flex-col" :inert="drawer || !!panel">
      <header
        v-if="composing && !child"
        class="workspace-header flex h-[var(--workspace-header-height)] shrink-0 items-center px-4"
      >
        <SidebarTrigger v-if="mobile || !pinned" :mobile="mobile" @click="openSidebar" />
        <span class="ml-2 truncate text-sm font-medium text-[var(--text-secondary)]">
          {{ standalone ? '新聊天' : '默认项目' }}
        </span>
        <MobileNewChatButton class="ml-auto" />
      </header>
      <WorkspaceHeader
        v-else
        :ancestor-path="path"
        :children-map="{ [root.node.id]: branches }"
        :is-mobile="mobile"
        :is-sidebar-collapsed="!pinned"
        :view-mode="dual ? 'dual' : 'single'"
        :composing-child="composing && child"
        :parent-anchor="current.anchor"
        :can-open-panorama="path.length > 0"
        @update:view-mode="dual = $event === 'dual'"
        @open-sidebar="openSidebar"
        @jump-parent="select(root)"
        @select-branch="selectBranch"
        @open-panorama="panel = 'panorama'"
      />
      <div class="flex min-h-0 flex-1">
        <section
          v-for="item in panes"
          :key="item.node.id"
          class="pane flex min-w-0 flex-1 flex-col overflow-hidden"
          :class="{ parent: item !== current }"
          :aria-label="item !== current ? '上级对话面板' : '当前对话面板'"
        >
          <DemoThread
            v-if="item.history.length"
            :thread="item"
            :compact="split"
            :mobile="mobile"
            :readonly="composing"
            @branch="branch"
            :branches="branches"
            @open-branch="selectBranch"
            @parent="select(root)"
          />
          <FirstQuestionLayout
            :centered="!item.history.length"
            :anchor="item.anchor"
            :compact="split"
          >
            <div :class="split ? 'px-3.5 pb-3' : mobile ? 'composer-spacing px-4' : 'composer-spacing px-6'">
              <DemoComposer
                v-model:model="item.draft.model"
                v-model:effort="item.draft.effort"
                v-model:verbosity="verbosity"
                :context-remaining="item.contextRemaining"
                :show-model="item.draft.model !== item.history.at(-1)?.model"
                :prompt="item.draft.filled ? item.remaining[0]?.prompt : undefined"
                :shortcut="
                  item.remaining.length ? undefined : item.anchor ? '回到原对话' : '从回答新建分支'
                "
                @action="composerAction(item)"
                @send="send(item)"
              />
            </div>
          </FirstQuestionLayout>
        </section>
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
        <IntroAction class="row active" label="进入工作区" />
      </section>
    </div>
  </div>
</template>

<style scoped>
aside {
  width: 260px;
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-default);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
[data-sidebar-drawer] {
  position: absolute;
  z-index: 11;
  inset: 0 auto 0 0;
  width: 84%;
  padding-bottom: 12px;
  border: none;
}
[data-sidebar-drawer]::after {
  content: '';
  position: absolute;
  inset-block: 0;
  left: calc(100% - 1px);
  width: calc(4cqi + 1px);
  pointer-events: none;
  background: var(--bg-sidebar);
  mask-image: linear-gradient(to right, black 1px, transparent);
}
.workspace {
  container-type: inline-size;
}
.parent {
  background: color-mix(in srgb, var(--bg-sidebar) 35%, transparent);
  border-right: 1px solid var(--border-default);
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
  gap: 8px;
  padding-inline: 6px;
  text-align: left;
}
.icon {
  justify-content: center;
  width: 36px;
  flex-shrink: 0;
  color: var(--text-secondary);
  border-radius: var(--radius-sm);
}
.row:hover,
.icon:hover {
  background-color: var(--bg-subtle);
  color: white;
}
.row[aria-pressed='true'],
.active {
  background: var(--accent-primary-soft);
  font-weight: 500;
}
.branch {
  padding-left: 22px;
}
[data-sidebar-drawer] .sidebar-action {
  position: static;
  opacity: 1;
  pointer-events: auto;
}
.dot {
  width: 5px;
  height: 5px;
  margin: 0 6px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--text-muted) 60%, transparent);
}
[aria-pressed='true'] .dot {
  background: color-mix(in srgb, var(--accent-primary) 80%, transparent);
}
.draft {
  width: 8px;
  height: 8px;
  border: 1px dashed var(--accent-primary);
  border-radius: 50%;
}
.mobile :deep(.workspace-header) {
  padding-inline: 8px;
  gap: 4px;
}
.mobile :deep(.workspace-header::after) {
  content: none;
}
.mobile :deep(.sidebar-heading) {
  gap: 0;
}
.mobile :deep(.sidebar-heading > svg) {
  width: 12px;
  height: 12px;
}
.mobile :deep(.sidebar-heading > button) {
  font-size: 14px;
  padding-inline: 0;
}
.mobile :deep(.first-question-heading) {
  font-size: 24px;
  line-height: 32px;
}
</style>
