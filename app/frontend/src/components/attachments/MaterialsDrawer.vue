<script setup lang="ts">
import { computed, watch } from 'vue';
import {
  AlertTriangle,
  Crosshair,
  Files,
  Loader2,
  Star,
  X,
} from 'lucide-vue-next';
import AttachmentTypeIcon from '@/components/attachments/AttachmentTypeIcon.vue';
import Badge from '@/components/ui/Badge.vue';
import Sheet from '@/components/ui/Sheet.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { formatFileSize, truncateFilenameMiddle } from '@/engine/attachmentRules';
import { useBranchStore } from '@/stores';
import type { MaterialRecord } from '@/types/api';

const props = defineProps<{
  open: boolean;
  isMobile: boolean;
  isDualActive: boolean;
  activePane: 'current' | 'parent';
  currentBranchId: string;
  parentBranchId: string | null;
}>();

const emit = defineEmits<{
  'update:open': [value: boolean];
  'switch-pane': [pane: 'current' | 'parent'];
  'locate-source': [material: MaterialRecord];
}>();

const branchStore = useBranchStore();

const targetBranchId = computed<string>(() => {
  if (props.isDualActive && props.activePane === 'parent' && props.parentBranchId) {
    return props.parentBranchId;
  }
  return props.currentBranchId;
});

const child = computed(() =>
  props.isDualActive && props.activePane === 'parent' ? null : branchStore.childSession,
);
const currentBranchTitle = computed(() =>
  branchStore.childSession
    ? '新建分支'
    : (branchStore.branchesById[props.currentBranchId]?.title ?? '当前对话'),
);
const parentBranchTitle = computed(() =>
  props.parentBranchId ? (branchStore.branchesById[props.parentBranchId]?.title ?? '上级对话') : '',
);
const targetBranchTitle = computed(() =>
  props.isDualActive && props.activePane === 'parent' && props.parentBranchId
    ? parentBranchTitle.value
    : currentBranchTitle.value,
);

const queryContext = computed(() =>
  child.value
    ? branchStore.childMaterialsQuery
    : branchStore.getViewMaterialsQuery(targetBranchId.value),
);
const isTargetHistorical = computed(() =>
  Boolean(queryContext.value.version_id || child.value?.isStale),
);

const canFocus = computed(
  () =>
    !isTargetHistorical.value &&
    (!!child.value || !branchStore.questionFilesLocked(targetBranchId.value)) &&
    !child.value?.requestId &&
    child.value?.status !== 'preparing' &&
    child.value?.status !== 'discarding',
);

const materialsResponse = computed(() =>
  branchStore.getCachedMaterials(targetBranchId.value, queryContext.value),
);
const isLoading = computed(() =>
  branchStore.isMaterialsLoading(targetBranchId.value, queryContext.value),
);

const items = computed<MaterialRecord[]>(() => materialsResponse.value?.items ?? []);
const newItems = computed(() => items.value.filter((item) => item.origin === 'new'));
const inheritedItems = computed(() => items.value.filter((item) => item.origin === 'inherited'));
const availableCount = computed(() => materialsResponse.value?.available_count ?? 0);

const targetFocusIds = computed<string[]>(
  () =>
    child.value?.focusAttachmentIds ??
    branchStore.questionDraftsByBranch[targetBranchId.value]?.focusAttachmentIds ?? [],
);

watch(
  () => [props.open, targetBranchId.value, isTargetHistorical.value, queryContext.value] as const,
  ([isOpen, bId]) => {
    if (isOpen && bId) {
      void branchStore.loadBranchAttachments(bId, queryContext.value);
    }
  },
  { immediate: true },
);

function handlePreview(event: MouseEvent, item: MaterialRecord) {
  if (item.availability === 'missing') return;
  const el = event.currentTarget as HTMLElement | null;
  const rect = el?.getBoundingClientRect();
  branchStore.openAttachmentPreview({
    branchId: targetBranchId.value,
    attachment: item,
    contextQuery: queryContext.value,
    sourceLabel: item.origin === 'new' ? '本次添加' : '上文带入',
    canFocusInTarget: canFocus.value,
    targetComposerBranchId: targetBranchId.value,
    targetChildKey: child.value?.key,
    isHistorical: isTargetHistorical.value,
    anchorRect: rect
      ? { top: rect.top, left: rect.left, width: rect.width, height: rect.height }
      : null,
  });
}

function handleToggleFocus(item: MaterialRecord) {
  if (!canFocus.value || item.availability === 'missing') return;
  if (child.value) branchStore.toggleChildFocusAttachment(item.attachment_id);
  else branchStore.toggleQuestionFocusAttachment(targetBranchId.value, item.attachment_id);
}
</script>

<template>
  <!-- 窄屏模式（< 960px）：复用右侧悬浮抽屉，与左侧导航抽屉互斥 -->
  <Sheet
    v-if="isMobile"
    :open="open"
    side="right"
    title="可用附件"
    :description="`${targetBranchTitle} · 共 ${availableCount} 份可用`"
    width-class="w-[min(320px,88vw)]"
    @update:open="emit('update:open', $event)"
  >
    <div data-testid="materials-drawer-mobile" class="space-y-4">
      <Badge v-if="isTargetHistorical" variant="warning">
        历史版本只读，不能设为重点参考
      </Badge>

      <div v-if="isLoading && items.length === 0" class="flex items-center gap-2 py-8 justify-center text-xs text-[var(--text-muted)]">
        <Loader2 :size="14" class="animate-spin" />
        正在加载附件…
      </div>

      <div
        v-else-if="items.length === 0"
        class="rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] px-3 py-8 text-center text-xs text-[var(--text-muted)]"
      >
        当前对话还没有已发送的附件。还没发送的草稿附件会显示在输入框里。
      </div>

      <template v-else>
        <section v-if="newItems.length > 0" class="space-y-1.5">
          <h3 class="text-[11px] font-semibold text-[var(--text-muted)]">
            本次添加（{{ newItems.length }}）
          </h3>
          <div class="space-y-1.5">
            <div
              v-for="item in newItems"
              :key="item.attachment_id"
              data-testid="material-list-item"
              :data-origin="item.origin"
              class="flex items-center gap-2 rounded-[var(--radius-md)] border px-2.5 py-2 transition-colors"
              :class="
                item.availability === 'missing'
                  ? 'border-[var(--status-danger)]/50 bg-[var(--status-danger-soft)]/40'
                  : 'border-[var(--border-default)] bg-[var(--bg-surface)] hover:border-[var(--accent-primary)]/60'
              "
            >
              <AttachmentTypeIcon :extension="item.extension" :size="15" />
              <button
                type="button"
                class="min-w-0 flex-1 text-left focus-visible:outline-none"
                :disabled="item.availability === 'missing'"
                @click="handlePreview($event, item)"
              >
                <p class="truncate text-xs font-medium text-[var(--text-primary)]">
                  {{ truncateFilenameMiddle(item.name, 26) }}
                </p>
                <p class="mt-0.5 text-[10px] text-[var(--text-muted)]">
                  {{ formatFileSize(item.size_bytes) }}
                  <span
                    v-if="item.availability === 'missing'"
                    class="ml-1 font-medium text-[var(--status-danger)]"
                  >
                    · 文件已丢失
                  </span>
                </p>
              </button>
              <div class="flex shrink-0 items-center gap-0.5">
                <button
                  type="button"
                  data-testid="material-locate-source"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
                  title="跳到所在提问"
                  aria-label="跳到所在提问"
                  @click="
                    emit('locate-source', item);
                    emit('update:open', false);
                  "
                >
                  <Crosshair :size="13" :stroke-width="1.75" />
                </button>
                <button
                  v-if="canFocus && item.availability === 'available'"
                  type="button"
                  data-testid="material-toggle-focus"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] transition-colors"
                  :class="
                    targetFocusIds.includes(item.attachment_id)
                      ? 'text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)]'
                      : 'text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
                  "
                  :title="targetFocusIds.includes(item.attachment_id) ? '取消重点参考' : '设为重点参考'"
                  @click="handleToggleFocus(item)"
                >
                  <Star
                    :size="13"
                    :stroke-width="1.8"
                    :class="targetFocusIds.includes(item.attachment_id) ? 'fill-current' : ''"
                  />
                </button>
              </div>
            </div>
          </div>
        </section>

        <section v-if="inheritedItems.length > 0" class="space-y-1.5">
          <h3 class="text-[11px] font-semibold text-[var(--text-muted)]">
            上文带入（{{ inheritedItems.length }}）
          </h3>
          <div class="space-y-1.5">
            <div
              v-for="item in inheritedItems"
              :key="item.attachment_id"
              data-testid="material-list-item"
              :data-origin="item.origin"
              class="flex items-center gap-2 rounded-[var(--radius-md)] border px-2.5 py-2 transition-colors"
              :class="
                item.availability === 'missing'
                  ? 'border-[var(--status-danger)]/50 bg-[var(--status-danger-soft)]/40'
                  : 'border-[var(--border-default)] bg-[var(--bg-surface)] hover:border-[var(--accent-primary)]/60'
              "
            >
              <AttachmentTypeIcon :extension="item.extension" :size="15" />
              <button
                type="button"
                class="min-w-0 flex-1 text-left focus-visible:outline-none"
                :disabled="item.availability === 'missing'"
                @click="handlePreview($event, item)"
              >
                <p class="truncate text-xs font-medium text-[var(--text-primary)]">
                  {{ truncateFilenameMiddle(item.name, 26) }}
                </p>
                <p class="mt-0.5 text-[10px] text-[var(--text-muted)]">
                  {{ formatFileSize(item.size_bytes) }}
                  <span
                    v-if="item.availability === 'missing'"
                    class="ml-1 font-medium text-[var(--status-danger)]"
                  >
                    · 文件已丢失
                  </span>
                </p>
              </button>
              <div class="flex shrink-0 items-center gap-0.5">
                <button
                  type="button"
                  data-testid="material-locate-source"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
                  title="跳到所在提问"
                  aria-label="跳到所在提问"
                  @click="
                    emit('locate-source', item);
                    emit('update:open', false);
                  "
                >
                  <Crosshair :size="13" :stroke-width="1.75" />
                </button>
                <button
                  v-if="canFocus && item.availability === 'available'"
                  type="button"
                  data-testid="material-toggle-focus"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] transition-colors"
                  :class="
                    targetFocusIds.includes(item.attachment_id)
                      ? 'text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)]'
                      : 'text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
                  "
                  :title="targetFocusIds.includes(item.attachment_id) ? '取消重点参考' : '设为重点参考'"
                  @click="handleToggleFocus(item)"
                >
                  <Star
                    :size="13"
                    :stroke-width="1.8"
                    :class="targetFocusIds.includes(item.attachment_id) ? 'fill-current' : ''"
                  />
                </button>
              </div>
            </div>
          </div>
        </section>
      </template>
    </div>
  </Sheet>

  <!-- 桌面宽屏（>= 960px）：可折叠右侧资料栏 -->
  <aside
    v-else-if="open"
    data-testid="materials-drawer-desktop"
    :data-target-branch-id="targetBranchId"
    :data-active-pane="activePane"
    aria-label="可用附件栏"
    class="flex h-full w-[296px] shrink-0 flex-col border-l border-[var(--border-default)] bg-[var(--bg-sidebar)]/65 text-[var(--text-primary)]"
  >
    <!-- 顶部标题与关闭按钮 -->
    <div class="flex items-center justify-between gap-2 border-b border-[var(--border-default)] px-3.5 py-2.5">
      <div class="flex min-w-0 items-center gap-1.5">
        <Files :size="14" :stroke-width="1.8" class="shrink-0 text-[var(--accent-primary)]" />
        <h2 class="truncate text-xs font-semibold text-[var(--text-primary)]">
          可用附件
        </h2>
        <span class="shrink-0 rounded-full bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-[var(--text-secondary)]">
          {{ availableCount }}
        </span>
      </div>
      <button
        type="button"
        data-testid="materials-drawer-close"
        class="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
        aria-label="收起附件栏"
        @click="emit('update:open', false)"
      >
        <X :size="14" :stroke-width="1.75" />
      </button>
    </div>

    <!-- 双栏对照活动面板标识与快捷切换（严禁合并左右权限） -->
    <div
      v-if="isDualActive && parentBranchId"
      class="border-b border-[var(--border-default)] bg-[var(--bg-canvas)]/55 px-3 py-2"
    >
      <div class="grid grid-cols-2 gap-1 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-subtle)]/70 p-0.5">
        <button
          type="button"
          data-testid="materials-pane-parent"
          class="truncate rounded-[var(--radius-sm)] px-2 py-1 text-[11px] font-medium transition-colors"
          :class="
            activePane === 'parent'
              ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          "
          :title="`上级对话 · ${parentBranchTitle}`"
          @click="emit('switch-pane', 'parent')"
        >
          上级对话
        </button>
        <button
          type="button"
          data-testid="materials-pane-current"
          class="truncate rounded-[var(--radius-sm)] px-2 py-1 text-[11px] font-medium transition-colors"
          :class="
            activePane === 'current'
              ? 'bg-[var(--bg-surface)] text-[var(--accent-primary)] shadow-xs'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          "
          :title="`当前对话 · ${currentBranchTitle}`"
          @click="emit('switch-pane', 'current')"
        >
          当前对话
        </button>
      </div>
      <p class="mt-1.5 truncate text-[11px] text-[var(--text-muted)]" :title="targetBranchTitle">
        {{ activePane === 'parent' ? '上级对话' : '当前对话' }} · {{ targetBranchTitle }}
      </p>
    </div>
    <div
      v-else
      class="border-b border-[var(--border-default)]/70 px-3.5 py-2 text-[11px] text-[var(--text-muted)]"
    >
      <span class="block truncate" :title="targetBranchTitle">{{ targetBranchTitle }}</span>
    </div>

    <!-- 附件分组列表 -->
    <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-3">
      <div
        v-if="isTargetHistorical"
        class="flex items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--status-warning)]/40 bg-[var(--status-warning-soft)] px-2.5 py-1.5 text-[11px] text-[var(--status-warning)]"
      >
        <AlertTriangle :size="13" class="shrink-0" />
        <span>历史版本只读，不能设为重点参考</span>
      </div>

      <div
        v-if="isLoading && items.length === 0"
        class="flex items-center justify-center gap-2 py-10 text-xs text-[var(--text-muted)]"
      >
        <Loader2 :size="14" class="animate-spin text-[var(--accent-primary)]" />
        正在加载附件…
      </div>

      <div
        v-else-if="items.length === 0"
        class="rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] bg-[var(--bg-surface)]/50 px-3 py-8 text-center text-xs leading-relaxed text-[var(--text-muted)]"
      >
        当前对话还没有已发送的附件。<br />
        还没发送的草稿附件会显示在输入框里。
      </div>

      <template v-else>
        <!-- 本次添加分组（查看已提交/历史版本时存在） -->
        <section v-if="newItems.length > 0" class="space-y-1.5">
          <h3 class="text-[11px] font-semibold text-[var(--text-muted)]">
            本次添加（{{ newItems.length }}）
          </h3>
          <div class="space-y-1.5">
            <div
              v-for="item in newItems"
              :key="item.attachment_id"
              data-testid="material-list-item"
              :data-origin="item.origin"
              class="flex items-center gap-2 rounded-[var(--radius-md)] border px-2.5 py-2 transition-colors"
              :class="
                item.availability === 'missing'
                  ? 'border-[var(--status-danger)]/50 bg-[var(--status-danger-soft)]/40'
                  : targetFocusIds.includes(item.attachment_id)
                    ? 'border-[var(--accent-primary)]/50 bg-[var(--accent-primary-soft)]/40'
                    : 'border-[var(--border-default)] bg-[var(--bg-surface)] hover:border-[var(--accent-primary)]/60'
              "
            >
              <AttachmentTypeIcon :extension="item.extension" :size="15" />
              <button
                type="button"
                class="min-w-0 flex-1 text-left focus-visible:outline-none disabled:cursor-not-allowed"
                :disabled="item.availability === 'missing'"
                @click="handlePreview($event, item)"
              >
                <Tooltip :text="item.name" position="left">
                  <span class="block truncate text-xs font-medium text-[var(--text-primary)]">
                    {{ truncateFilenameMiddle(item.name, 22) }}
                  </span>
                </Tooltip>
                <span class="mt-0.5 block text-[10px] text-[var(--text-muted)]">
                  {{ formatFileSize(item.size_bytes) }}
                  <span
                    v-if="item.availability === 'missing'"
                    class="ml-1 font-medium text-[var(--status-danger)]"
                  >
                    · 文件已丢失
                  </span>
                </span>
              </button>

              <div class="flex shrink-0 items-center gap-0.5">
                <button
                  type="button"
                  data-testid="material-locate-source"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  title="跳到所在提问"
                  aria-label="跳到所在提问"
                  @click="emit('locate-source', item)"
                >
                  <Crosshair :size="13" :stroke-width="1.75" />
                </button>
                <button
                  v-if="canFocus && item.availability === 'available'"
                  type="button"
                  data-testid="material-toggle-focus"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  :class="
                    targetFocusIds.includes(item.attachment_id)
                      ? 'text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)]'
                      : 'text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
                  "
                  :title="targetFocusIds.includes(item.attachment_id) ? '取消重点参考' : '设为重点参考'"
                  :aria-label="
                    targetFocusIds.includes(item.attachment_id)
                      ? `取消 ${item.name} 重点参考`
                      : `将 ${item.name} 设为重点参考`
                  "
                  @click="handleToggleFocus(item)"
                >
                  <Star
                    :size="13"
                    :stroke-width="1.8"
                    :class="targetFocusIds.includes(item.attachment_id) ? 'fill-current' : ''"
                  />
                </button>
              </div>
            </div>
          </div>
        </section>

        <!-- 路径继承分组 -->
        <section v-if="inheritedItems.length > 0" class="space-y-1.5">
          <h3 class="text-[11px] font-semibold text-[var(--text-muted)]">
            上文带入（{{ inheritedItems.length }}）
          </h3>
          <div class="space-y-1.5">
            <div
              v-for="item in inheritedItems"
              :key="item.attachment_id"
              data-testid="material-list-item"
              :data-origin="item.origin"
              class="flex items-center gap-2 rounded-[var(--radius-md)] border px-2.5 py-2 transition-colors"
              :class="
                item.availability === 'missing'
                  ? 'border-[var(--status-danger)]/50 bg-[var(--status-danger-soft)]/40'
                  : targetFocusIds.includes(item.attachment_id)
                    ? 'border-[var(--accent-primary)]/50 bg-[var(--accent-primary-soft)]/40'
                    : 'border-[var(--border-default)] bg-[var(--bg-surface)] hover:border-[var(--accent-primary)]/60'
              "
            >
              <AttachmentTypeIcon :extension="item.extension" :size="15" />
              <button
                type="button"
                class="min-w-0 flex-1 text-left focus-visible:outline-none disabled:cursor-not-allowed"
                :disabled="item.availability === 'missing'"
                @click="handlePreview($event, item)"
              >
                <Tooltip :text="item.name" position="left">
                  <span class="block truncate text-xs font-medium text-[var(--text-primary)]">
                    {{ truncateFilenameMiddle(item.name, 22) }}
                  </span>
                </Tooltip>
                <span class="mt-0.5 block text-[10px] text-[var(--text-muted)]">
                  {{ formatFileSize(item.size_bytes) }}
                  <span
                    v-if="item.availability === 'missing'"
                    class="ml-1 font-medium text-[var(--status-danger)]"
                  >
                    · 文件已丢失
                  </span>
                </span>
              </button>

              <div class="flex shrink-0 items-center gap-0.5">
                <button
                  type="button"
                  data-testid="material-locate-source"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  title="跳到所在提问"
                  aria-label="跳到所在提问"
                  @click="emit('locate-source', item)"
                >
                  <Crosshair :size="13" :stroke-width="1.75" />
                </button>
                <button
                  v-if="canFocus && item.availability === 'available'"
                  type="button"
                  data-testid="material-toggle-focus"
                  class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  :class="
                    targetFocusIds.includes(item.attachment_id)
                      ? 'text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)]'
                      : 'text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
                  "
                  :title="targetFocusIds.includes(item.attachment_id) ? '取消重点参考' : '设为重点参考'"
                  :aria-label="
                    targetFocusIds.includes(item.attachment_id)
                      ? `取消 ${item.name} 重点参考`
                      : `将 ${item.name} 设为重点参考`
                  "
                  @click="handleToggleFocus(item)"
                >
                  <Star
                    :size="13"
                    :stroke-width="1.8"
                    :class="targetFocusIds.includes(item.attachment_id) ? 'fill-current' : ''"
                  />
                </button>
              </div>
            </div>
          </div>
        </section>
      </template>
    </div>
  </aside>
</template>
