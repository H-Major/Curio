<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  ArrowUp,
  Check,
  ChevronDown,
  ChevronRight,
  Folder,
  GitBranch,
  PanelLeft,
  Paperclip,
  Plus,
  SquarePen,
  X,
} from 'lucide-vue-next';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import SidebarAccountMenu from '@/components/layout/SidebarAccountMenu.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import FirstQuestionLayout from '@/components/workspace/FirstQuestionLayout.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import DemoThread from './DemoThread.vue';
import { debounce, debounceAnchor, race, search, thread, type ExampleThread } from './conversation';
import { harnesses } from './harnesses';

const props = defineProps<{ mobile: boolean }>();
const pinned = ref(true);
const drawer = ref(false);
const expanded = ref(true);
const dual = ref(true);
const panel = ref<'models' | 'panorama' | 'project'>();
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
const root = ref(thread('search', search, model.value));
const children = ref([thread('debounce', debounce, model.value, debounceAnchor)]);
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

function select(item: ExampleThread, draft = false) {
  current.value = item;
  composing.value = draft;
  filled.value = draft;
  toolsOpen.value = false;
  model.value = item.followUpModel ?? item.model;
  panel.value = undefined;
  drawer.value = false;
  if (item.anchor) expanded.value = true;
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
    children.value = [children.value[0], current.value];
  } else {
    root.value = current.value;
  }
  select(current.value);
}
function showModels() {
  toolsOpen.value = false;
  drawer.value = false;
  panel.value = 'models';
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
      <button class="row" @click="panel = 'project'">
        <Folder :size="17" />默认项目<ChevronDown class="ml-auto" :size="16" />
      </button>
      <button
        class="row"
        :aria-pressed="composing && !child"
        @click="select(thread('search', search, model), true)"
      >
        <SquarePen :size="17" />新会话
      </button>
      <div class="mt-2 flex items-center rounded-[10px]" :class="{ active: !child && !composing }">
        <button
          class="grid size-7 place-items-center"
          aria-label="显示下级分支"
          :aria-expanded="expanded"
          @click="expanded = !expanded"
        >
          <component :is="expanded ? ChevronDown : ChevronRight" :size="15" />
        </button>
        <button class="h-9 flex-1 text-left" @click="select(root)">{{ root.node.title }}</button>
      </div>
      <div v-if="expanded" class="pl-4">
        <button
          v-for="item in children"
          :key="item.node.id"
          class="row"
          :aria-pressed="!composing && item.node.id === current.node.id"
          @click="select(item)"
        >
          <span class="size-1.5 rounded-full bg-white/40"></span>{{ item.node.title }}
        </button>
        <div v-if="composing && child" class="row active"><GitBranch :size="15" />新建分支</div>
      </div>
      <div class="mt-auto flex">
        <SidebarAccountMenu email="demo@example.com" @open-settings="showModels" />
      </div>
    </aside>

    <div class="flex min-w-0 flex-1 flex-col" :inert="drawer || !!panel">
      <WorkspaceHeader
        :ancestor-path="path"
        :children-map="{ search: branches }"
        :is-mobile="mobile"
        :is-sidebar-collapsed="!pinned"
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
                  v-if="
                    !toolsOpen && (composing || model !== (current.followUpModel ?? current.model))
                  "
                  class="px-2 pt-1 pb-2 text-xs text-[var(--text-secondary)]"
                  role="status"
                >
                  {{ harness.display_name }} · {{ model }}
                </p>
                <p v-if="filled" class="px-2 pt-1 pb-2">{{ prompt }}</p>
                <div class="flex items-center gap-2">
                  <button
                    class="icon text-[var(--accent-primary)]"
                    :aria-label="toolsOpen ? '收起工具' : '展开工具'"
                    :aria-expanded="toolsOpen"
                    @click="toolsOpen = !toolsOpen"
                  >
                    <Plus :size="21" :class="{ 'rotate-45': toolsOpen }" />
                  </button>
                  <button
                    v-if="toolsOpen"
                    disabled
                    aria-label="添加附件"
                    class="flex flex-1 items-center gap-2 text-xs text-[var(--text-muted)]"
                  >
                    <Paperclip :size="16" />预览不支持上传附件
                  </button>
                  <button
                    v-else-if="!composing && current.followUpModel"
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
                  <button
                    v-if="!toolsOpen"
                    class="max-w-[50%] truncate rounded-full bg-[var(--bg-subtle)] px-3.5 py-1.5 text-sm text-[var(--text-muted)] hover:text-white"
                    :title="harness.display_name + ' · ' + model"
                    aria-label="选择 Harness 和模型"
                    @click="showModels"
                  >
                    {{ harness.display_name }}
                  </button>
                  <button
                    v-if="filled"
                    class="icon bg-white text-black"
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

    <div
      v-if="panel"
      class="absolute inset-0 z-20 grid place-items-center bg-black/40 p-4"
      @click.self="panel = undefined"
    >
      <section
        class="min-h-0 max-h-full w-full max-w-80 overflow-y-auto rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 text-sm shadow-lg"
        role="dialog"
        aria-labelledby="panel-title"
      >
        <div class="mb-2 flex items-center justify-between pl-2">
          <h3 id="panel-title" class="font-medium">
            {{ panel === 'models' ? '提问选项' : panel === 'project' ? '切换项目' : '对话全景图' }}
          </h3>
          <button ref="closePanel" class="icon" aria-label="关闭" @click="panel = undefined">
            <X :size="18" />
          </button>
        </div>
        <template v-if="panel === 'models'">
          <div v-for="item in harnesses" :key="item.icon_key" class="mb-2">
            <p class="flex items-center gap-2 px-2 py-1 font-medium">
              <HarnessIcon :harness="item.icon_key" :size="17" />{{ item.display_name }}
            </p>
            <button
              v-for="option in item.models"
              :key="option"
              class="row text-[var(--text-secondary)]"
              :aria-pressed="model === option"
              @click="
                model = option;
                panel = undefined;
              "
            >
              <span class="pl-6">{{ option }}</span>
              <Check v-if="model === option" :size="15" class="ml-auto" />
            </button>
          </div>
        </template>
        <button v-else-if="panel === 'project'" class="row active" @click="panel = undefined">
          <Check :size="16" />默认项目
        </button>
        <template v-else>
          <button class="row" @click="select(root)">{{ root.node.title }}</button>
          <div class="ml-4 border-l border-[var(--border-strong)] pl-2">
            <button v-for="item in children" :key="item.node.id" class="row" @click="select(item)">
              <GitBranch :size="15" />{{ item.node.title }}
            </button>
          </div>
        </template>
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
