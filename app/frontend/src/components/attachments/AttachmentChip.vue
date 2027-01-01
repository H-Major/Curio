<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  AlertTriangle,
  Check,
  FolderOpen,
  Loader2,
  RotateCcw,
  Plus,
  X,
} from 'lucide-vue-next';
import Tooltip from '@/components/ui/Tooltip.vue';
import {
  extractFileExtension,
  formatFileSize,
  truncateFilenameMiddle,
  type ClientUploadStatus,
} from '@/engine/attachmentRules';
import { formatErrorDisplay } from '@/lib/errorMessages';
import type { ApiErrorPayload, Attachment } from '@/types/api';
import AttachmentTypeIcon from './AttachmentTypeIcon.vue';

const props = withDefaults(
  defineProps<{
    mode: 'draft' | 'submitted';
    name: string;
    sizeBytes?: number;
    extension?: string;
    state?: ClientUploadStatus;
    progress?: number;
    justCompleted?: boolean;
    hasLocalFile?: boolean;
    attachment?: Attachment | null;
    error?: ApiErrorPayload | null;
    focused?: boolean;
    disabled?: boolean;
    removeOnly?: boolean;
    compact?: boolean;
  }>(),
  {
    sizeBytes: undefined,
    extension: '',
    state: 'ready',
    progress: 0,
    justCompleted: false,
    hasLocalFile: false,
    attachment: null,
    error: null,
    focused: false,
    disabled: false,
    compact: false,
  },
);

const emit = defineEmits<{
  preview: [rect: { top: number; left: number; width: number; height: number }];
  remove: [];
  retry: [];
  reselect: [file: File];
  'toggle-focus': [];
}>();

const chipRef = ref<HTMLElement | null>(null);
const reselectInputRef = ref<HTMLInputElement | null>(null);

const resolvedExt = computed(() => props.extension || props.attachment?.extension || extractFileExtension(props.name));
const displayName = computed(() => truncateFilenameMiddle(props.name, props.compact ? 22 : 28));
const suffix = computed(() => {
  const dot = props.name.lastIndexOf('.');
  return dot > 0 ? props.name.slice(dot) : '';
});
const sizeLabel = computed(() => props.sizeBytes === undefined ? '' : formatFileSize(props.sizeBytes));
const isMissing = computed(() => props.attachment?.availability === 'missing');
const isFailed = computed(() => props.mode === 'draft' && props.state === 'failed');
const isUploading = computed(
  () => props.mode === 'draft' && (props.state === 'uploading' || props.state === 'confirming'),
);
const isQueued = computed(
  () => props.mode === 'draft' && (props.state === 'queued_local' || props.state === 'reserved'),
);
const percent = computed(() => Math.max(0, Math.min(100, props.progress)));
const isReady = computed(() => props.mode === 'draft' && props.state === 'ready');

const canPreview = computed(() => {
  if (isMissing.value) return false;
  if (props.mode === 'submitted') return Boolean(props.attachment);
  return isReady.value && Boolean(props.attachment);
});

const statusText = computed(() => {
  if (isMissing.value) return '文件已丢失';
  if (props.mode === 'submitted') return '已附带';
  if (props.state === 'queued_local' || props.state === 'reserved') return '等待上传';
  if (props.state === 'uploading') return `${percent.value}%`;
  if (props.state === 'confirming') return '处理中';
  if (props.state === 'failed') return formatErrorDisplay(props.error) || '上传失败';
  return props.justCompleted ? '已上传' : '';
});

function handleCardClick() {
  if (!canPreview.value) return;
  const rect = chipRef.value?.getBoundingClientRect();
  emit(
    'preview',
    rect
      ? { top: rect.top, left: rect.left, width: rect.width, height: rect.height }
      : { top: 200, left: 200, width: 180, height: 42 },
  );
}

function handleReselectClick() {
  reselectInputRef.value?.click();
}

function handleReselectChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (file) {
    emit('reselect', file);
  }
}
</script>

<template>
  <div
    ref="chipRef"
    data-testid="attachment-chip"
    :data-mode="mode"
    :data-state="mode === 'submitted' ? (isMissing ? 'missing' : 'attached') : state"
    class="relative overflow-hidden text-left"
    :class="[
      mode === 'draft' ? 'draft-chip' : 'file-card max-w-full',
      isFailed || isMissing
        ? 'border-[var(--status-danger)]/60 bg-[var(--status-danger-soft)]/50'
        : focused
          ? 'border-[var(--border-strong)]'
          : '',
      canPreview
        ? 'cursor-pointer hover:border-[var(--control-outline)]/70 focus-within:ring-2 focus-within:ring-[var(--control-outline)]/35'
        : '',
      mode === 'submitted' && (compact ? 'max-w-[220px]' : 'max-w-[268px]'),
    ]"
    :tabindex="canPreview ? 0 : undefined"
    :role="canPreview ? 'button' : undefined"
    :aria-label="
      canPreview
        ? `预览附件 ${name}（${sizeLabel}）`
        : sizeLabel ? `附件 ${name}（${sizeLabel}${statusText ? `，${statusText}` : ''}）` : `附件 ${name}`
    "
    @click="handleCardClick"
    @keydown.enter.self.prevent="handleCardClick"
    @keydown.space.self.prevent="handleCardClick"
  >
    <AttachmentTypeIcon :extension="resolvedExt" :badge="mode === 'submitted'" />

    <div class="min-w-0 flex-1">
      <div class="flex items-center gap-1.5">
        <Tooltip
          v-if="mode === 'draft'"
          class="min-w-0"
          :text="[name, sizeLabel, statusText].filter(Boolean).join(' · ')"
        >
          <span class="truncate">{{ name.slice(0, name.length - suffix.length) }}</span>
          <span v-if="suffix" class="max-w-[10ch] shrink-0 truncate">{{ suffix }}</span>
        </Tooltip>
        <Tooltip v-else :text="name" position="top" :disabled="displayName === name">
          <span class="block truncate text-xs font-medium text-[var(--text-primary)]">
            {{ displayName }}
          </span>
        </Tooltip>

        <Check
          v-if="isReady && justCompleted && !isMissing"
          :size="12"
          :stroke-width="2.2"
          data-testid="upload-just-completed-tick"
          class="shrink-0 text-[var(--status-success)] transition-transform duration-150 motion-reduce:transition-none"
          aria-label="已上传"
        />
        <Loader2
          v-else-if="isUploading || isQueued"
          :size="12"
          :stroke-width="2"
          class="shrink-0 animate-spin text-[var(--accent-primary)] motion-reduce:animate-none"
          aria-hidden="true"
        />
        <AlertTriangle
          v-else-if="isFailed || isMissing"
          :size="12"
          :stroke-width="2"
          class="shrink-0 text-[var(--status-danger)]"
          aria-hidden="true"
        />
        <span v-if="state === 'uploading'" class="shrink-0 text-[11px] tabular-nums">
          {{ statusText }}
        </span>
      </div>

      <div v-if="mode === 'submitted'" class="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] leading-tight">
        <span class="shrink-0 tabular-nums text-[var(--text-muted)]">{{ sizeLabel }}</span>
        <span :class="isMissing ? 'text-[var(--status-danger)]' : 'text-[var(--text-secondary)]'">
          · {{ statusText }}
        </span>
      </div>
    </div>

    <span
      v-if="isUploading || (isReady && justCompleted && !isMissing)"
      class="file-progress"
      role="progressbar"
      :aria-label="name"
      :aria-valuenow="isReady ? 100 : percent"
    >
      <span
        class="transition-transform duration-150 motion-reduce:transition-none"
        :style="{ transform: `scaleX(${isReady ? 1 : percent / 100})` }"
      />
    </span>

    <!-- 草稿操作：引用、重试、重选和移除 -->
    <div v-if="mode === 'draft'" class="flex shrink-0 items-center gap-0.5" @click.stop>
      <button
        v-if="isReady && !isMissing && !disabled && !removeOnly"
        type="button"
        data-testid="attachment-toggle-focus"
        :aria-pressed="focused"
        class="inline-flex h-5 w-5 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--control-outline)]"
        :class="
          focused
            ? 'text-[var(--text-primary)] hover:bg-[var(--control-selected)]'
            : 'text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
        "
        :title="focused ? '取消引用' : '引用文件'"
        :aria-label="focused ? `取消 ${name} 的引用` : `引用 ${name}`"
        @click="emit('toggle-focus')"
      >
        <Check v-if="focused" :size="14" aria-hidden="true" />
        <Plus v-else :size="14" aria-hidden="true" />
      </button>

      <template v-if="isFailed && !disabled">
        <button
          v-if="hasLocalFile"
          type="button"
          data-testid="attachment-retry"
          class="inline-flex h-5 cursor-pointer items-center gap-0.5 rounded-[var(--radius-sm)] px-[3.5px] text-[10px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--control-selected)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--control-outline)]"
          :aria-label="`重试上传 ${name}`"
          @click="emit('retry')"
        >
          <RotateCcw :size="12" :stroke-width="1.8" />
          <span class="scale-110">重试</span>
        </button>
        <button
          v-else
          type="button"
          data-testid="attachment-reselect"
          class="inline-flex h-5 cursor-pointer items-center gap-0.5 rounded-[var(--radius-sm)] px-[3.5px] text-[10px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--control-selected)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--control-outline)]"
          :aria-label="`重新选择替换 ${name}`"
          @click="handleReselectClick"
        >
          <FolderOpen :size="12" :stroke-width="1.8" />
          <span class="scale-110">重新选择</span>
        </button>
        <input
          ref="reselectInputRef"
          type="file"
          class="hidden"
          @change="handleReselectChange"
        />
      </template>

      <button
        v-if="!disabled"
        type="button"
        data-testid="attachment-remove"
        class="draft-remove inline-flex h-5 w-5 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--control-outline)]"
        :title="isUploading || isQueued ? '取消并移除' : '移除附件'"
        :aria-label="`移除 ${name}`"
        @click="emit('remove')"
      >
        <X :size="13" :stroke-width="1.9" />
      </button>
    </div>
  </div>
  <span v-if="isFailed || (mode === 'draft' && isMissing)" class="self-center break-all text-xs text-[var(--status-danger)]">
    {{ statusText }}
  </span>
</template>
