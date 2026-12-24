<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { computed, watch } from 'vue';
import { AlertTriangle, Crosshair, Star } from 'lucide-vue-next';
import AttachmentTypeIcon from '@/components/attachments/AttachmentTypeIcon.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { formatFileSize, truncateFilenameMiddle } from '@/engine/attachmentRules';
import { useBranchStore } from '@/stores';
import type { MaterialRecord } from '@/types/api';

const props = defineProps<{
  isMobile: boolean;
  isDualActive: boolean;
  activePane: 'current' | 'parent';
  currentBranchId: string;
  parentBranchId: string | null;
}>();

const emit = defineEmits<{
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
const groups = computed(() =>
  [
    { label: '本次添加', items: items.value.filter((item) => item.origin === 'new') },
    { label: '上文带入', items: items.value.filter((item) => item.origin === 'inherited') },
  ].filter((group) => group.items.length),
);
const availableCount = computed(() => materialsResponse.value?.available_count ?? 0);

const targetFocusIds = computed<string[]>(
  () =>
    child.value?.focusAttachmentIds ??
    branchStore.questionDraftsByBranch[targetBranchId.value]?.focusAttachmentIds ??
    [],
);

watch(
  () =>
    [
      targetBranchId.value,
      queryContext.value,
      branchStore.branchesById[targetBranchId.value],
    ] as const,
  ([bId]) => {
    if (bId) {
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
  <div
    :data-testid="isMobile ? 'materials-drawer-mobile' : 'materials-drawer-desktop'"
    :data-target-branch-id="targetBranchId"
    :data-active-pane="activePane"
    class="flex min-h-0 flex-1 flex-col"
  >
    <!-- 双栏对照活动面板标识与快捷切换（严禁合并左右权限） -->
    <div
      v-if="isDualActive && parentBranchId"
      class="border-b border-[var(--border-default)] bg-[var(--bg-canvas)]/55 px-3 py-2"
    >
      <div
        class="grid grid-cols-2 gap-1 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-subtle)]/70 p-0.5"
      >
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
        {{ activePane === 'parent' ? '上级对话' : '当前对话' }} · {{ targetBranchTitle }} ·
        {{ availableCount }} 份可用
      </p>
    </div>
    <div v-else class="flex items-center gap-2 px-3.5 pt-3 text-xs text-[var(--text-muted)]">
      <span class="flex-1 truncate" :title="targetBranchTitle">{{ targetBranchTitle }}</span>
      <span class="shrink-0 tabular-nums">{{ availableCount }} 份可用</span>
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

      <div v-if="isLoading && items.length === 0" aria-busy="true" class="mx-3 py-5">
        <ContentSkeleton />
      </div>

      <div
        v-else-if="items.length === 0"
        class="rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] bg-[var(--bg-surface)]/50 px-3 py-8 text-center text-xs leading-relaxed text-[var(--text-muted)]"
      >
        当前对话还没有已发送的附件。<br />
        还没发送的草稿附件会显示在输入框里。
      </div>

      <template v-else>
        <section v-for="group in groups" :key="group.label" class="space-y-1.5">
          <h3 class="text-[11px] font-semibold text-[var(--text-muted)]">
            {{ group.label }}（{{ group.items.length }}）
          </h3>
          <div class="space-y-1.5">
            <div
              v-for="item in group.items"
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
                class="min-w-0 flex-1 text-left focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed"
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
                  :title="
                    targetFocusIds.includes(item.attachment_id) ? '取消重点参考' : '设为重点参考'
                  "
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
  </div>
</template>
