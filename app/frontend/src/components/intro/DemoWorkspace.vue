<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  ArrowUp,
  Copy,
  Ellipsis,
  FolderCode,
  Layers,
  Menu,
  MessagesSquare,
  Mic,
  Monitor,
  PanelRight,
  Plus,
  X,
} from 'lucide-vue-next';
import StatusLight from '@/remote/StatusLight.vue';
import DemoSidebar from './DemoSidebar.vue';
import ModelIcon from '../ui/ModelIcon.vue';
import SessionNote from '../workspace/SessionNote.vue';
import { effortLabel } from '@/lib/effortOrder';
import { useDisplayText } from '@/lib/displayText';
import { sharedSessionMessage } from '@/lib/sessionMessages';
import { frontend, backend, exchange } from './conversation';
import { activity, type Scene } from './previewTour';
import DemoRightSidebar from './DemoRightSidebar.vue';

const props = defineProps<{ scene: Scene; mobile?: boolean }>();
const tr = useDisplayText();
const linux = computed(() => props.mobile && props.scene.linux);
const topic = computed(() => (linux.value ? backend : frontend));
const backendLabel = computed(() => ({
  name: tr(backend.title) + ' · Linux',
  model: { native_id: backend.model },
}));
const sharedSession = computed(() => sharedSessionMessage([backendLabel.value]));

const messages = ref<HTMLElement>();
const notes = computed(() => {
  if (!props.scene.sent) return [];
  const peer = linux.value
    ? { name: tr(frontend.title) + ' · MacBook Pro', model: { native_id: frontend.model } }
    : backendLabel.value;
  return exchange.slice(0, props.scene.replied ? 2 : 1).map((text, i) => ({
    direction: (i === 0) !== linux.value ? ('sent' as const) : ('received' as const),
    ...peer,
    content: tr(text),
    references: [],
  }));
});
watch(
  [() => props.scene, linux],
  () => {
    const feed = messages.value;
    if (feed) feed.scrollTop = feed.scrollHeight;
  },
  { deep: true, flush: 'post' },
);
</script>

<template>
  <div class="workspace flex min-h-0 flex-1 flex-col text-base" :class="{ mobile }">
    <div v-if="!mobile" class="hosts">
      <span class="selected"><Layers :size="15" />{{ tr('全部设备') }}</span>
      <span
        ><Monitor :size="15" />{{ tr('本机') }} · MacBook Pro<StatusLight
          state="已连接"
          :activity="activity(scene, 'MacBook Pro')"
      /></span>
      <span>Linux<StatusLight state="已连接" :activity="activity(scene, 'Linux')" /></span>
      <Plus :size="17" />
    </div>
    <div class="relative flex min-h-0 flex-1">
      <DemoSidebar v-if="!mobile || scene.drawer" :scene="scene" :mobile="mobile" />
      <div class="pane flex min-w-0 flex-1 flex-col">
        <div class="row h-13 shrink-0 px-5 font-medium">
          <Menu v-if="mobile" data-tour="drawer" :size="18" />
          <span class="truncate">{{ tr(topic.title) }}</span>
          <PanelRight class="ml-auto shrink-0" data-tour="tools" :size="19" />
        </div>
        <div
          ref="messages"
          class="feed min-h-0 flex-1 overflow-hidden px-5 pt-3 pb-2 leading-relaxed"
        >
          <p class="question">{{ tr(topic.question) }}</p>
          <p>{{ tr(topic.answer) }}</p>
          <div class="row mt-2 mb-4 text-[var(--text-muted)]">
            <Copy :size="15" /><Ellipsis :size="17" />
          </div>
          <div v-if="scene.sent && !linux" class="question">
            <SessionNote v-if="sharedSession" :message="sharedSession" class="mb-1" />
            <p>{{ tr(frontend.followUp) }}</p>
          </div>
          <SessionNote v-for="note in notes" :key="note.direction" :message="note" />
          <p v-if="scene.result && !linux" class="mt-3">{{ scene.result }}</p>
        </div>
        <div class="mx-4 mb-3 shrink-0">
          <div class="row mb-2 text-xs text-[var(--text-secondary)]">
            <FolderCode :size="14" />{{ linux ? 'search-api' : 'search-ui' }}
            <span v-if="!mobile || !scene.filtered" class="ml-auto">{{
              linux ? 'Linux' : 'MacBook Pro'
            }}</span>
          </div>
          <div
            data-tour="drop"
            class="composer-surface"
            :class="{ dropping: !mobile && scene.hovering }"
          >
            <span
              v-if="!mobile && scene.reference"
              class="reference mb-2 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs"
            >
              <ModelIcon :model="backendLabel.model" :size="14" />{{ backendLabel.name
              }}<X :size="13" />
            </span>
            <div class="row px-1 py-1">
              <MessagesSquare :size="19" class="shrink-0" />
              <Plus :size="20" class="shrink-0" />
              <span v-if="!mobile && scene.draft" class="flex-1 text-sm">{{ scene.draft }}</span>
              <span v-else class="flex-1 truncate text-[var(--text-muted)]">{{
                tr('输入你的问题…')
              }}</span>
              <span
                class="flex shrink-0 items-center rounded-full text-sm text-[var(--text-muted)]"
                :class="mobile ? 'h-9 gap-1 px-1' : 'h-8 gap-1.5 bg-[var(--bg-subtle)] px-3'"
              >
                <ModelIcon :model="topic.model" :size="mobile ? 19 : 16" />
                {{ effortLabel(topic.effort) }}
              </span>
              <ArrowUp
                v-if="!mobile && scene.draft"
                data-tour="send"
                class="size-8 shrink-0 rounded-full bg-white p-1.5 text-black"
              />
              <Mic v-else :size="19" />
            </div>
          </div>
        </div>
      </div>
      <DemoRightSidebar v-if="!mobile && scene.files" :test-file="scene.testFile" />
    </div>
  </div>
</template>

<style scoped>
.row,
.hosts,
.hosts > span {
  display: flex;
  align-items: center;
  gap: 10px;
}
.hosts {
  height: 36px;
  flex: none;
  gap: 4px;
  padding-inline: 8px;
  background: var(--bg-sidebar);
  border-bottom: 1px solid var(--border-default);
}
.hosts > span {
  height: 28px;
  font-size: 13px;
  gap: 6px;
  padding-inline: 12px;
  border-radius: 8px;
}
.hosts .selected {
  background: var(--bg-canvas);
  box-shadow: 0 0 0 1px var(--border-default);
}
.reference {
  background: color-mix(in srgb, var(--text-muted) 16%, var(--bg-surface));
}
.dropping {
  box-shadow: 0 0 0 1px var(--accent-primary);
}
.question {
  margin: 0 0 16px auto;
  max-width: 85%;
  width: fit-content;
  padding: 9px 16px;
  border-radius: 22px;
  background: var(--bg-user-bubble);
}
.feed {
  overflow-wrap: anywhere;
}
.feed :deep(.break-all) {
  word-break: normal;
}
@media (prefers-reduced-motion: no-preference) {
  .feed > :deep(button),
  .question {
    animation: arrive 0.28s ease-out;
  }
}
@keyframes arrive {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}
</style>
