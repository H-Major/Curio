<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { ArrowUp, Check, Download, Files, MousePointer2, Plus, Star } from 'lucide-vue-next';
import AttachmentDropHint from '@/components/attachments/AttachmentDropHint.vue';
import { checklistRequest } from './conversation';
import DemoFileInfo from './DemoFileInfo.vue';
import DemoMaterials from './DemoMaterials.vue';

const tr = useDisplayText();

const { attachments, files, prompt } = checklistRequest;
const materials = [...attachments, ...files];
</script>

<template>
  <div data-scene class="materials-stage grid text-xs" aria-hidden="true">
    <div class="upload composer-surface relative self-center p-3">
      <div v-for="file in attachments" :key="file.name" class="attachment file-card mb-2">
        <DemoFileInfo :file="file" />
        <span class="file-progress"><span class="progress" /></span>
        <Check :size="15" class="done text-[var(--status-success)]" />
      </div>
      <p class="px-1 pt-1 pb-3 text-[13px]">{{ tr(prompt) }}</p>
      <div class="flex items-center justify-between pl-1">
        <Plus :size="18" />
        <span
          class="send relative grid size-8 place-items-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)]"
        >
          <ArrowUp :size="18" />
          <MousePointer2 class="pointer" :size="22" />
        </span>
      </div>
      <AttachmentDropHint class="drop" :label="tr('松开添加附件')">
        <MousePointer2 class="pointer" :size="22" />
      </AttachmentDropHint>
    </div>
    <div class="library">
      <DemoMaterials :files="materials">
        <template #title>
          <span
            class="mr-auto flex items-center gap-2 text-sm font-semibold text-[var(--text-primary)]"
          >
            <Files :size="17" />{{ tr('资料') }}
          </span>
        </template>
        <template #default="{ file }">
          <span class="ml-auto flex shrink-0 items-center gap-3 text-[var(--text-muted)]">
            <Download v-if="file.version" :size="14" />
            <span v-if="file === attachments[0]" class="reference relative">
              <Star class="star" :size="15" fill="currentColor" />
              <MousePointer2 class="pointer" :size="21" />
            </span>
            <Star v-else :size="15" />
          </span>
        </template>
      </DemoMaterials>
    </div>
  </div>
</template>

<style scoped>
.materials-stage {
  container-type: inline-size;
  padding: clamp(0.875rem, 2vw, 1.5rem);
}
.upload,
.library {
  grid-area: 1 / 1;
  min-width: 0;
}
.upload,
.pointer {
  display: none;
}
.pointer {
  position: absolute;
  top: 50%;
  left: 50%;
  fill: white;
  stroke: black;
  stroke-width: 1.5;
  filter: drop-shadow(0 2px 3px var(--overlay-backdrop));
}
.library :deep(.file-card) {
  padding-block: 0.75rem;
}
.upload,
.drop,
.upload .file-card,
.library :deep(.file-card) {
  border: 0;
  box-shadow: none;
}
.upload {
  background: var(--bg-surface);
}
.reference {
  color: var(--accent-primary);
}
@container (width < 17rem) {
  .attachment {
    gap: 0.375rem;
    padding-inline: 0.5rem;
  }
  .file-progress {
    width: 18%;
  }
}

/* 共用工作区的投放提示、附件卡片和进度条。只有图示按时间模拟上传。 */
@media (prefers-reduced-motion: no-preference) {
  .materials-stage[data-playing] {
    --cycle: 9s var(--ease-standard) forwards;
  }
  [data-playing] .upload {
    display: block;
    animation: submit var(--cycle);
  }
  [data-playing] .pointer {
    display: block;
  }
  [data-playing] .drop {
    animation: drop-files var(--cycle);
  }
  [data-playing] .drop :deep(.bundle) {
    animation: drag-files var(--cycle);
  }
  [data-playing] .progress {
    animation: upload-file var(--cycle);
    animation-timing-function: ease-in-out;
  }
  [data-playing] .done {
    animation: complete var(--cycle);
  }
  [data-playing] .attachment + .attachment :is(.progress, .done) {
    animation-delay: -0.28s;
  }
  [data-playing] .send {
    animation: send var(--cycle);
  }
  [data-playing] .send .pointer {
    animation: send-pointer var(--cycle);
  }
  [data-playing] .library {
    animation: show-materials var(--cycle);
  }
  [data-playing] .library .pointer {
    animation: select-file var(--cycle);
  }
  [data-playing] .star {
    animation: mark-file var(--cycle);
  }
}
@keyframes drag-files {
  0% {
    opacity: 0;
    transform: translate(-3rem, -1rem) rotate(-10deg);
  }
  8%,
  14% {
    opacity: 1;
    transform: translate(0);
  }
  18%,
  100% {
    opacity: 0;
    transform: scale(0.85);
  }
}
@keyframes drop-files {
  0%,
  15% {
    opacity: 1;
  }
  19%,
  100% {
    opacity: 0;
  }
}
@keyframes upload-file {
  0%,
  17% {
    transform: scaleX(0);
  }
  34%,
  100% {
    transform: scaleX(1);
  }
}
@keyframes complete {
  0%,
  32% {
    opacity: 0;
  }
  35%,
  100% {
    opacity: 1;
  }
}
@keyframes send-pointer {
  0%,
  17% {
    opacity: 0;
    transform: translate(calc(2rem - 50cqi), -6.5rem);
  }
  22%,
  41% {
    opacity: 1;
  }
  35% {
    transform: translate(0);
  }
  44%,
  100% {
    opacity: 0;
  }
}
@keyframes send {
  0%,
  34% {
    background-color: var(--border-strong);
  }
  36%,
  42%,
  100% {
    background-color: var(--accent-primary);
    transform: scale(1);
  }
  39% {
    transform: scale(0.9);
  }
}
@keyframes submit {
  0%,
  41% {
    opacity: 1;
  }
  46%,
  100% {
    opacity: 0;
  }
}
@keyframes show-materials {
  0%,
  41% {
    opacity: 0;
    transform: translateX(12px);
  }
  48%,
  100% {
    opacity: 1;
    transform: translateX(0);
  }
}
@keyframes select-file {
  0%,
  51% {
    opacity: 0;
    transform: translate(-4rem, 2rem);
  }
  56%,
  66% {
    opacity: 1;
  }
  62% {
    transform: translate(0);
  }
  72%,
  100% {
    opacity: 0;
  }
}
@keyframes mark-file {
  0%,
  63% {
    color: var(--text-muted);
    fill: transparent;
  }
  66%,
  100% {
    color: var(--accent-primary);
    fill: currentColor;
  }
}
</style>
