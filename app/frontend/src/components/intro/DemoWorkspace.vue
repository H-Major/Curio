<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, nextTick, provide, ref, toRef, watch, type ComponentPublicInstance } from 'vue';
import {
  ChevronDown,
  ChevronRight,
  Folder,
  FolderCode,
  FolderOpen,
  MousePointer2,
  PanelLeft,
  PanelLeftClose,
  Plus,
  SquarePen,
  X,
} from 'lucide-vue-next';
import DeploymentLink from './DeploymentLink.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import SidebarAccountMenu from '@/components/layout/SidebarAccountMenu.vue';
import SidebarTitle from '@/components/layout/SidebarTitle.vue';
import RightSidebarToggle from '@/components/workspace/RightSidebarToggle.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { useDrawerTransition } from '@/composables/useDrawerTransition';
import { CHATS } from '@/engine/catalog';
import type { ResponseVerbosity } from '@/types/api';
import DemoComposer from './DemoComposer.vue';
import DemoPanorama from './DemoPanorama.vue';
import DemoRightSidebar, { type DemoFileKey, type DemoRightTab } from './DemoRightSidebar.vue';
import DemoSettings from './DemoSettings.vue';
import DemoThread from './DemoThread.vue';
import {
  checklist,
  debounce,
  delay,
  devFix,
  race,
  search,
  thread,
  type ExampleThread,
  type ExampleTree,
} from './conversation';
import { demoHarnesses, harnessForModel } from './harnesses';
import type { IntroFeature } from './FeatureShowcase.vue';
import { usePreviewTour, useTourCursor, type TourSelection } from './previewTour';

const tr = useDisplayText();

function localizedNode(node: ExampleThread['node']) {
  return { ...node, title: tr(node.title) };
}

const props = defineProps<{ mobile: boolean; autoplay?: boolean }>();
const pinned = ref(true);
const drawer = ref(false);
const mountedDrawer = ref(false);
const { drawerPanel, leavingForNavigation } = useDrawerTransition(() => drawer.value, mountedDrawer);
const showDrawer = computed(
  () => props.mobile && (drawer.value || (leavingForNavigation.value && mountedDrawer.value)),
);
const showProjects = ref(true);
const projectOpen = ref<Record<'default' | 'dev', boolean>>({ default: true, dev: false });
const treeMode = ref(false);
const dual = ref(true);
const panel = ref<'settings' | 'panorama' | 'project'>();
const rightOpen = ref(false);
const rightTab = ref<DemoRightTab>('materials');
const requestedFile = ref<{ key: DemoFileKey; seq: number }>();
let fileRequestSeq = 0;
const guidanceState = ref<'queued' | 'guided' | 'withdrawn'>();
const closePanel = ref<HTMLButtonElement>();
watch(panel, () => closePanel.value?.focus({ preventScroll: true }), { flush: 'post' });
const sidebar = computed(() => (props.mobile ? showDrawer.value : pinned.value));
watch(
  () => props.mobile,
  () => {
    drawer.value = false;
    if (props.mobile && !props.autoplay) rightOpen.value = false;
  },
);

const defaultModel = demoHarnesses[0].models[0].id;
const verbosity = ref<ResponseVerbosity>('default');
const approvalMode = ref<'auto' | 'manual'>('auto');
const voiceEnabled = ref(true);

const demoProjects = [
  { id: 'default' as const, title: '默认项目', development: false, workDir: undefined },
  {
    id: 'dev' as const,
    title: 'search-ui',
    development: true,
    workDir: '~/projects/search-ui',
  },
];

const trees = ref<ExampleTree[]>([
  {
    project: 'default',
    standalone: false,
    root: thread(search, defaultModel, 1),
    children: props.autoplay
      ? []
      : [debounce, delay].map((topic) => thread(topic, defaultModel, 2, topic.quote)),
    expanded: true,
  },
  {
    project: 'dev',
    standalone: false,
    root: thread(devFix, defaultModel, 1),
    children: [],
    expanded: true,
  },
  {
    project: 'chats',
    standalone: true,
    root: thread(checklist, defaultModel, 2),
    children: [],
    expanded: true,
  },
]);

const conversation = ref(trees.value[0]);
const standalone = computed(() => conversation.value.standalone);
const currentProject = computed(() =>
  demoProjects.find((item) => item.id === conversation.value.project),
);
const isDevProject = computed(() => !!currentProject.value?.development);

// 复用会话顶栏的排列开关与手机新聊天入口，所有操作都留在示例数据内。
provide('workspaceActions', {
  isMobile: toRef(props, 'mobile'),
  treeMode,
  toggleTreeMode: () => {
    treeMode.value = !treeMode.value;
  },
  newSessionProject: computed(() =>
    standalone.value ? CHATS : conversation.value.project,
  ),
  createTree: (projectId: string) =>
    start(projectId === CHATS, projectId === 'dev' ? 'dev' : 'default'),
});

const root = computed(() => conversation.value.root);
const children = computed(() => conversation.value.children);
const current = ref(children.value[0] ?? root.value);
const composing = computed(() => !current.value.history.length);
const child = computed(() => !!current.value.anchor);
const path = computed(() => {
  if (!child.value) return composing.value ? [] : [root.value.node];
  return composing.value ? [root.value.node] : [root.value.node, current.value.node];
});
const branches = computed(() => children.value.map((item) => item.node));
const headerPath = computed(() => path.value.map(localizedNode));
const headerChildren = computed(() => ({ [root.value.node.id]: branches.value.map(localizedNode) }));
const split = computed(() => child.value && dual.value && !props.mobile);
const panes = computed(() => (split.value ? [root.value, current.value] : [current.value]));

const sessionFiles = computed(() => {
  const turns = [
    ...root.value.history,
    ...(current.value === root.value ? [] : current.value.history),
  ];
  return turns.flatMap((turn) => [...(turn.attachments ?? []), ...(turn.files ?? [])]);
});

const showRightToggle = computed(
  () => !props.mobile || isDevProject.value || sessionFiles.value.length > 0,
);

watch(isDevProject, (dev) => {
  rightTab.value = dev ? 'git' : 'materials';
});

function treesFor(projectId: 'default' | 'dev' | 'chats') {
  return trees.value.filter((tree) => tree.project === projectId);
}

function flatItemsFor(projectId: 'default' | 'dev' | 'chats') {
  const list: { tree: ExampleTree; item: ExampleThread; isDraft?: boolean }[] = [];
  for (const tree of treesFor(projectId)) {
    if (tree === conversation.value && composing.value && child.value) {
      list.push({ tree, item: current.value, isDraft: true });
    }
    for (const item of tree.children) list.push({ tree, item });
    list.push({ tree, item: tree.root });
  }
  return list;
}

function openRight(tab: DemoRightTab) {
  rightTab.value = tab;
  rightOpen.value = true;
  drawer.value = false;
}

function openChangedFile(path: string) {
  const key: DemoFileKey = path.includes('search.test')
    ? 'test'
    : path.toLowerCase().endsWith('.md')
      ? 'readme'
      : 'search';
  requestedFile.value = { key, seq: ++fileRequestSeq };
  openRight('files');
}

function handleGuidanceAction(action: 'steer' | 'withdraw' | 'restore') {
  if (action === 'steer') guidanceState.value = 'guided';
  else if (action === 'withdraw') guidanceState.value = 'withdrawn';
  else guidanceState.value = 'queued';
}

function toggleRight() {
  if (!rightOpen.value) {
    rightTab.value = isDevProject.value ? 'git' : 'materials';
  }
  rightOpen.value = !rightOpen.value;
}

function composerAction(item: ExampleThread) {
  if (item.remaining.length) item.draft.filled = true;
  else if (item.anchor) select(root.value);
  else branch(item.history[0].answer);
}

function start(standaloneChat: boolean, projectId: 'default' | 'dev' = 'default') {
  const id = standaloneChat ? 'new-chat' : `new-session-${projectId}`;
  const item = thread(
    { ...search, id, title: '给搜索框加防抖' },
    current.value.draft.model,
  );
  if (!standaloneChat) projectOpen.value[projectId] = true;
  select(item, {
    project: standaloneChat ? 'chats' : projectId,
    root: item,
    standalone: standaloneChat,
    children: [],
    expanded: true,
  });
}

function select(item: ExampleThread, tree = conversation.value) {
  conversation.value = tree;
  current.value = item;
  panel.value = undefined;
  if (drawer.value && !props.autoplay) leavingForNavigation.value = true;
  drawer.value = false;
  if (item.anchor) tree.expanded = true;
  if (tree.project === 'default' || tree.project === 'dev') {
    projectOpen.value[tree.project] = true;
  }
}

function selectBranch(id: string) {
  select(children.value.find((item) => item.node.id === id) ?? root.value);
}

// 从「多端访问」进入时接上图中的问题。访客已操作过的对话和草稿优先。
const interacted = ref(false);
const composers = new Map<string, { startVoice: () => void }>();
function setComposer(id: string, el: Element | ComponentPublicInstance | null) {
  if (el && 'startVoice' in el && typeof el.startVoice === 'function') {
    composers.set(id, el as { startVoice: () => void });
  } else {
    composers.delete(id);
  }
}
function openAccessExample(mobile: boolean) {
  if (interacted.value) return;
  selectBranch(delay.id);
  if (mobile) current.value.draft.filled = true;
}
async function openFeature(feature: IntroFeature) {
  panel.value = undefined;
  drawer.value = false;
  if (feature === 'voice') {
    voiceEnabled.value = true;
    rightOpen.value = false;
    await nextTick();
    composers.get(current.value.node.id)?.startVoice();
    return;
  }
  if (feature === 'panorama' || feature === 'tabs') {
    const defaultTree = trees.value.find((tree) => tree.project === 'default');
    if (defaultTree) {
      defaultTree.expanded = true;
      select(defaultTree.children[0] ?? defaultTree.root, defaultTree);
    }
    rightOpen.value = false;
    if (feature === 'tabs') {
      treeMode.value = true;
      pinned.value = true;
      drawer.value = props.mobile;
      return;
    }
    await nextTick();
    panel.value = 'panorama';
    return;
  }
  const example = trees.value.find((tree) =>
    feature === 'materials' ? tree.root.node.id === checklist.id : tree.project === 'dev',
  );
  if (!example) return;
  select(example.root, example);
  await nextTick();
  if (feature === 'guidance') {
    guidanceState.value = 'queued';
    rightOpen.value = false;
    return;
  }
  guidanceState.value = undefined;
  openRight(feature === 'directory' ? 'git' : feature);
}
function tourTarget(): IntroFeature | 'delay' | 'parent' | undefined {
  if (panel.value === 'panorama') return 'panorama';
  if (rightOpen.value && rightTab.value !== 'materials') return rightTab.value;
  if (guidanceState.value) return 'guidance';
  if (treeMode.value || drawer.value) return 'tabs';
  if (current.value === root.value) return 'parent';
  if (current.value.node.id === delay.id) return 'delay';
}
defineExpose({ openAccessExample, openFeature, tourTarget, openParent: () => select(root.value) });

function branch(quote: string, topic = race) {
  select(thread(topic, root.value.draft.model, 0, quote, root.value.node.id));
}

function send(item: ExampleThread) {
  const turn = item.remaining.shift();
  if (!turn) return;
  const prev = item.history.at(-1);
  const prevHarness = prev ? harnessForModel(prev.model).icon_key : undefined;
  const nextHarness = harnessForModel(item.draft.model).icon_key;
  const switchedFrom =
    prevHarness && prevHarness !== nextHarness ? prevHarness : undefined;

  item.draft.filled = false;
  item.history.push({ ...turn, model: item.draft.model, switchedFrom });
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

// Only the inert instance runs this sequence. Use fresh threads on each lap so
// streaming never mutates the shared examples or a visitor's manual progress.
const stage = ref<HTMLElement>();
const selection = ref<TourSelection>();
const { position, pressing, move, click } = useTourCursor(stage, !!props.autoplay);
const typing = ref('');
const streaming = ref(false);
const tourRunning = ref(!!props.autoplay);
if (props.autoplay) {
  usePreviewTour(tour(), () => {
    tourRunning.value = false;
  });
}

function* streamAnswer(item: ExampleThread) {
  const turn = item.history.at(-1)!;
  const full = tr(turn.answer);
  streaming.value = true;
  turn.answer = '';
  yield 360;
  for (let i = 0; i < full.length; i += 2) {
    turn.answer = full.slice(0, i + 2);
    yield 72;
  }
  streaming.value = false;
  yield 1500;
}

function* ask() {
  yield* click('.pane:not(.parent) [data-tour="compose"]', 600, .75);
  for (const char of tr(current.value.remaining[0].prompt)) {
    typing.value += char;
    yield 95;
  }
  yield 240;
  yield* click('.pane:not(.parent) [data-tour="send"]', 480);
  typing.value = '';
  send(current.value);
  yield* streamAnswer(current.value);
}

function* createBranch(topic: typeof debounce) {
  const quote = `[data-tour-quote="${topic.id}"]`;
  yield* move(quote, 760, 0);
  selection.value = { id: topic.id, menu: false };
  yield* move(quote, 480, 1);
  selection.value.menu = true;
  yield 380;
  yield* click('.tour-create', 400);
  selection.value = undefined;
  branch(topic.quote, topic);
  yield 560;
  yield* ask();
}

function* tour() {
  const [example, dev] = trees.value;
  projectOpen.value.dev = false;
  rightOpen.value = false;
  treeMode.value = false;
  example.children = [];
  select(example.root, example);
  yield* streamAnswer(example.root);

  yield* createBranch(debounce);
  yield* ask();
  yield* click('[data-testid="jump-parent-button"]');
  select(example.root);
  yield 600;
  yield* createBranch(delay);

  yield* click('[data-testid="open-panorama-button"]');
  panel.value = 'panorama';
  yield 1300;
  yield* click(`[data-tour-node="${debounce.id}"]`);
  selectBranch(debounce.id);
  yield 850;

  if (props.mobile) {
    yield* click('[data-sidebar-trigger]');
    openSidebar();
  } else {
    yield* click('.workspace-header [role="switch"]');
    treeMode.value = true;
  }
  yield 550;
  yield* click('[data-tour-project="dev"]');
  projectOpen.value.dev = true;
  yield 320;
  yield* click(`[data-tour-thread="${devFix.id}"]`, 430);
  select(dev.root, dev);
  yield 750;
  yield* click('[data-testid="demo-right-sidebar-toggle"]');
  toggleRight();
  yield 2000;
  for (const tab of ['files', 'terminal'] as const) {
    yield* click(`[data-tour-tab="${tab}"]`, 450);
    openRight(tab);
    if (tab === 'files') {
      yield 1200;
      yield* click('[data-tour-file="readme"]', 400);
      requestedFile.value = { key: 'readme', seq: ++fileRequestSeq };
    }
    yield 1850;
  }
}
</script>

<template>
  <div
    ref="stage"
    class="workspace relative flex min-h-0 flex-1 bg-[var(--bg-canvas)] text-[var(--text-primary)]"
    :class="{ mobile, autoplay: tourRunning }"
    @click.capture="interacted = true"
    @contextmenu.capture="interacted = true"
    @keydown.capture="interacted = true"
    @keydown.esc="
      panel = undefined;
      drawer = false;
      rightOpen = false;
    "
  >
    <div
      v-if="showDrawer"
      :inert="!drawer || undefined"
      class="preview-backdrop absolute inset-0 z-10 bg-[var(--overlay-backdrop)]"
      @click="drawer = false"
    ></div>
    <aside
      v-if="sidebar"
      ref="drawerPanel"
      :data-sidebar-drawer="showDrawer ? '' : undefined"
      :aria-label="tr('示例会话')"
      :inert="panel || (mobile && !drawer) ? true : undefined"
    >
      <div
        class="flex h-[var(--workspace-header-height)] shrink-0 items-center justify-between pr-2 pl-6"
      >
        <BrandBadge />
        <button
          class="icon"
          :aria-label="showDrawer ? tr('关闭侧栏') : tr('收起侧栏')"
          @click="mobile ? (drawer = false) : (pinned = false)"
        >
          <component
            :is="showDrawer ? PanelLeftClose : PanelLeft"
            :size="showDrawer ? 18 : 20"
            :stroke-width="1.75"
          />
        </button>
      </div>
      <div class="sidebar-navigation flex min-h-0 flex-1 flex-col pt-1 text-sm [--row-inset:13.5px]">
        <button
          class="sidebar-new-chat row mb-2 font-medium"
          :aria-pressed="standalone && composing && !child"
          @click="start(true)"
        >
          <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />{{ tr('新聊天') }}
        </button>
        <div class="sidebar-row flex items-center font-medium text-[var(--text-secondary)]">
          <button
            class="row min-w-0 flex-1"
            :aria-expanded="showProjects"
            @click="showProjects = !showProjects"
          >
            <span class="inline-flex items-center gap-1">
              {{ tr('项目') }}
              <component
                :is="showProjects ? ChevronDown : ChevronRight"
                :size="16"
                aria-hidden="true"
              />
            </span>
          </button>
          <button class="sidebar-action" :aria-label="tr('新建项目')" @click="panel = 'project'">
            <Plus :size="18" />
          </button>
        </div>

        <div class="min-h-0 flex-1 overflow-y-auto">
          <template v-if="showProjects">
            <section v-for="proj in demoProjects" :key="proj.id" class="mb-0.5">
              <div class="sidebar-row flex items-center">
                <button
                  class="row min-w-0 flex-1"
                  :class="{ 'font-semibold': !standalone && conversation.project === proj.id }"
                  :data-tour-project="proj.id"
                  :aria-expanded="projectOpen[proj.id]"
                  @click="projectOpen[proj.id] = !projectOpen[proj.id]"
                >
                  <component
                    :is="
                      proj.development
                        ? FolderCode
                        : projectOpen[proj.id]
                          ? FolderOpen
                          : Folder
                    "
                    :size="18"
                    :stroke-width="1.7"
                    class="shrink-0"
                    aria-hidden="true"
                  />
                  <SidebarTitle>{{ tr(proj.title) }}</SidebarTitle>
                </button>
                <button
                  class="sidebar-action"
                  :aria-label="tr('在') + tr(proj.title) + tr('中新建会话')"
                  @click="start(false, proj.id)"
                >
                  <Plus :size="17" />
                </button>
              </div>

              <div v-if="projectOpen[proj.id]" class="space-y-0.5">
                <template v-if="!treeMode">
                  <template
                    v-for="entry in flatItemsFor(proj.id)"
                    :key="entry.item.node.id + (entry.isDraft ? '-draft' : '')"
                  >
                    <div v-if="entry.isDraft" class="row active">
                      <span class="w-[18px] shrink-0" aria-hidden="true" />
                      <span class="draft" />{{ tr('新建分支') }}
                    </div>
                    <button
                      v-else
                      class="row"
                      :class="{ active: entry.item === current }"
                      :data-tour-thread="entry.item.node.id"
                      :aria-pressed="entry.item === current"
                      @click="select(entry.item, entry.tree)"
                    >
                      <span class="w-[18px] shrink-0" aria-hidden="true" />
                      <SidebarTitle>{{ tr(entry.item.node.title) }}</SidebarTitle>
                    </button>
                  </template>
                </template>
                <template v-else>
                  <div v-for="tree in treesFor(proj.id)" :key="tree.root.node.id">
                    <div
                      class="flex items-center rounded-[var(--radius-md)]"
                      :class="{ active: tree.root === current }"
                    >
                      <button
                        class="row min-w-0 flex-1"
                        :data-tour-thread="tree.root.node.id"
                        @click="select(tree.root, tree)"
                      >
                        <span class="w-[18px] shrink-0" aria-hidden="true" />
                        <SidebarTitle>{{ tr(tree.root.node.title) }}</SidebarTitle>
                      </button>
                      <button
                        v-if="
                          tree.children.length || (tree === conversation && composing && child)
                        "
                        class="mr-1 grid size-5 place-items-center text-[var(--text-muted)]"
                        :aria-label="tree.expanded ? tr('折叠下级分支') : tr('展开下级分支')"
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
                        <span class="draft"></span>{{ tr('新建分支') }}
                      </div>
                      <button
                        v-for="item in tree.children"
                        :key="item.node.id"
                        class="row branch"
                        :aria-pressed="item === current"
                        @click="select(item, tree)"
                      >
                        <span class="dot" aria-hidden="true"></span>
                        <SidebarTitle>{{ tr(item.node.title) }}</SidebarTitle>
                      </button>
                    </div>
                  </div>
                </template>
              </div>
            </section>
          </template>

          <h3
            class="mt-2.5 flex h-9 items-center pl-1.5 font-medium text-[var(--text-secondary)]"
          >
            {{ tr('聊天') }}
          </h3>
          <div class="space-y-0.5">
            <div v-for="tree in treesFor('chats')" :key="tree.root.node.id">
              <button
                class="row"
                :class="{ active: tree.root === current }"
                :aria-pressed="tree.root === current"
                @click="select(tree.root, tree)"
              >
                <SidebarTitle>{{ tr(tree.root.node.title) }}</SidebarTitle>
              </button>
            </div>
          </div>
        </div>
      </div>
      <div class="flex shrink-0 px-[13.5px] py-2">
        <SidebarAccountMenu :mobile="mobile" @open-settings="showSettings" />
      </div>
    </aside>

    <div
      class="@container relative flex min-w-0 flex-1 overflow-hidden"
      :inert="drawer || panel ? true : undefined"
    >
      <div class="flex min-w-0 flex-1 flex-col" :inert="(mobile && rightOpen) || undefined">
        <WorkspaceHeader
          :title="composing && !child ? (standalone ? tr('新聊天') : tr(currentProject?.title ?? '默认项目')) : undefined"
          :ancestor-path="headerPath"
          :children-map="headerChildren"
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
        >
          <template #right-toggle>
            <RightSidebarToggle
              v-if="showRightToggle"
              data-testid="demo-right-sidebar-toggle"
              :open="rightOpen"
              @toggle="toggleRight"
            />
          </template>
        </WorkspaceHeader>
        <div class="relative flex min-h-0 min-w-0 flex-1 overflow-hidden">
          <section
            v-for="item in panes"
            :key="item.node.id"
            class="pane flex min-w-0 flex-1 flex-col overflow-hidden"
            :class="{ parent: item !== current }"
            :aria-label="item !== current ? tr('上级对话面板') : tr('当前对话面板')"
          >
            <DemoThread
              v-if="item.history.length"
              :thread="item"
              :compact="split"
              :mobile="mobile"
              :readonly="composing"
              :streaming="streaming && item === current"
              :selection="selection"
              :branches="branches"
              :guidance-state="item.node.id === devFix.id ? guidanceState : undefined"
              @branch="branch"
              @open-branch="selectBranch"
              @parent="select(root)"
              @open-materials="openRight('materials')"
              @open-file="openChangedFile"
              @guidance-action="handleGuidanceAction"
            />
            <FirstQuestionLayout
              :centered="!item.history.length"
              :anchor="item.anchor"
              :compact="split"
            >
              <div
                :class="
                  split
                    ? 'px-3.5 pb-3'
                    : mobile
                      ? 'composer-spacing px-4'
                      : 'composer-spacing px-6'
                "
              >
                <DemoComposer
                  :ref="(el) => setComposer(item.node.id, el)"
                  v-model:model="item.draft.model"
                  v-model:effort="item.draft.effort"
                  v-model:verbosity="verbosity"
                  :mobile="mobile"
                  :voice-enabled="voiceEnabled"
                  :project="currentProject"
                  :materials-count="sessionFiles.length || undefined"
                  :context-remaining="item.contextRemaining"
                  :previous-harness="
                    item.history.length
                      ? harnessForModel(item.history.at(-1)!.model).icon_key
                      : undefined
                  "
                  :show-model="item.draft.model !== item.history.at(-1)?.model"
                  :prompt="
                    tourRunning && item === current
                      ? typing
                      : item.draft.filled ? item.remaining[0]?.prompt : undefined
                  "
                  :next-prompt="item.remaining[0]?.prompt"
                  :shortcut="
                    item.remaining.length ? undefined : item.anchor ? tr('回到原对话') : tr('从回答新建分支')
                  "
                  @action="composerAction(item)"
                  @send="send(item)"
                  @open-materials="openRight('materials')"
                  @open-files="openRight('files')"
                />
              </div>
            </FirstQuestionLayout>
          </section>
        </div>
      </div>
      <DemoRightSidebar
        v-if="rightOpen"
        v-model:active="rightTab"
        :mobile="mobile"
        :development="isDevProject"
        :work-dir="currentProject?.workDir"
        :files="sessionFiles"
        :requested-file="requestedFile"
        @close="rightOpen = false"
      />
    </div>

    <DemoSettings
      v-if="panel === 'settings'"
      v-model:verbosity="verbosity"
      v-model:approval-mode="approvalMode"
      v-model:voice-enabled="voiceEnabled"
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
          <h3 id="panel-title" class="font-medium">{{ tr('新建项目') }}</h3>
          <button ref="closePanel" class="icon" :aria-label="tr('关闭')" @click="panel = undefined">
            <X :size="18" />
          </button>
        </div>
        <p class="px-2 pb-3 text-[var(--text-secondary)]">
          {{ tr('在自己的电脑上部署 Curio，就能创建项目、选择本机工作目录。') }}
        </p>
        <DeploymentLink class="row active justify-center" />
      </section>
    </div>
    <span
      v-if="tourRunning"
      class="tour-cursor"
      :class="{ pressing }"
      :style="position"
      aria-hidden="true"
    >
      <MousePointer2 :size="28" :stroke-width="1.5" class="fill-white stroke-black drop-shadow-md" />
    </span>
  </div>
</template>

<style scoped>
aside:not(.right-sidebar) {
  width: 260px;
  background: var(--bg-sidebar);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.sidebar-navigation {
  padding-inline: var(--row-inset);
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
.mobile [data-sidebar-drawer] :is(.sidebar-new-chat, .sidebar-settings) {
  font-size: 1.125rem;
  line-height: 1.75rem;
}
.mobile [data-sidebar-drawer] :is(.sidebar-new-chat, .sidebar-settings) > :deep(svg) {
  width: 20px;
  height: 20px;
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
}
.mobile :deep(.workspace-header),
.mobile :deep(.workspace-navigation) {
  gap: 4px;
}
.mobile :deep(.sidebar-heading) {
  gap: 0;
}
.mobile :deep(.sidebar-heading > :is(button, span)) {
  font-size: 14px;
  padding-inline: 0;
}
.mobile :deep(.first-question-heading) {
  font-size: 24px;
  line-height: 32px;
}
.tour-cursor {
  position: absolute;
  z-index: 30;
  pointer-events: none;
  translate: -4px -4px;
  transition-property: left, top;
  transition-timing-function: ease-in-out;
}
.tour-cursor svg {
  transform-origin: 4px 4px;
  transition: scale 120ms;
}
.tour-cursor.pressing svg {
  scale: .78;
}
.tour-cursor.pressing::before {
  content: '';
  position: absolute;
  left: 4px;
  top: 4px;
  translate: -50% -50%;
  border: 2px solid white;
  border-radius: 50%;
  width: 32px;
  height: 32px;
  animation: pointer-press 180ms ease-out;
}
@keyframes pointer-press {
  from { scale: .35; }
  to { opacity: 0; }
}
@media (prefers-reduced-motion: no-preference) {
  .preview-backdrop[inert] {
    opacity: 0;
    transition: opacity var(--drawer-navigation-motion);
  }
  .preview-backdrop[inert] + [data-sidebar-drawer] {
    transform: translateX(calc(-100% - 4cqi));
    transition: transform var(--drawer-navigation-motion);
  }
  .autoplay .pane:not(.parent),
  .autoplay :deep([role="dialog"]) {
    animation: enter-scene .4s var(--ease-standard);
  }
  .autoplay :deep([data-sidebar-drawer]) {
    animation: open-drawer .4s var(--ease-standard);
  }
  .autoplay :deep(.right-sidebar) {
    animation: open-tools .4s var(--ease-standard);
  }
  .autoplay :deep(.diff-line) {
    animation: enter-scene .28s calc(var(--step) * .14s) backwards;
  }
  .autoplay :deep(.prompt)::after {
    content: '';
    border-right: 2px solid var(--accent-primary);
  }
}
@keyframes enter-scene {
  from { opacity: 0; translate: 0 10px; }
}
@keyframes open-drawer {
  from { transform: translateX(-100%); }
}
@keyframes open-tools {
  from { transform: translateX(100%); }
}
</style>
