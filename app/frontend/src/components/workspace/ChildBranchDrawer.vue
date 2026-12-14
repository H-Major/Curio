<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  GitBranchPlus,
  Loader2,
  Quote,
} from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Sheet from '@/components/ui/Sheet.vue';
import Textarea from '@/components/ui/Textarea.vue';
import { formatErrorDisplay } from '@/lib/errorMessages';
import { useBranchStore, useSettingsStore } from '@/stores';
import ModelEffortPicker from './ModelEffortPicker.vue';

const emit = defineEmits<{
  created: [payload: { treeId: string; branchId: string; runId: string | null }];
}>();

const branchStore = useBranchStore();
const settingsStore = useSettingsStore();

const quoteExpanded = ref(false);

const drawer = computed(() => branchStore.childDrawer);
const isPreparing = computed(() => drawer.value.status === 'preparing');
const parentBranchTitle = computed(() => {
  const parentId = drawer.value.parentBranchId;
  if (!parentId) return '';
  return branchStore.branchesById[parentId]?.title ?? '';
});

const effortMismatch = computed(() => {
  const cap = settingsStore.getModelCapabilityById(drawer.value.model);
  if (!cap || !cap.supports_effort) return false;
  if (!drawer.value.effort) return true;
  return !cap.efforts.some((e) => e.value === drawer.value.effort);
});

const modelUnavailable = computed(() => {
  const cap = settingsStore.getModelCapabilityById(drawer.value.model);
  return Boolean(cap && !cap.available);
});

const canSubmit = computed(() => {
  if (isPreparing.value) return false;
  if (!drawer.value.question.trim()) return false;
  if (effortMismatch.value || modelUnavailable.value) return false;
  return true;
});

async function handleModelChange(modelId: string) {
  const cap = settingsStore.getModelCapabilityById(modelId);
  if (cap && !cap.supports_effort) {
    branchStore.updateChildDrawerField({ model: modelId, effort: null });
    await settingsStore.selectGlobalCombo(modelId, null);
    return;
  }
  const currentEffort = drawer.value.effort;
  const valid = Boolean(cap && currentEffort && cap.efforts.some((e) => e.value === currentEffort));
  branchStore.updateChildDrawerField({
    model: modelId,
    effort: valid ? currentEffort : null,
  });
  await settingsStore.selectGlobalModel(modelId);
}

async function handleEffortChange(effort: string | null) {
  branchStore.updateChildDrawerField({ effort });
  if (drawer.value.model) {
    await settingsStore.selectGlobalCombo(drawer.value.model, effort);
  }
}

async function handleSubmit() {
  if (!canSubmit.value) return;
  const result = await branchStore.submitChildDrawer();
  if (result) {
    emit('created', result);
  }
}

function handleOpenChange(open: boolean) {
  if (!open) {
    branchStore.closeChildDrawer();
  }
}
</script>

<template>
  <Sheet
    :open="drawer.open"
    side="right"
    title="深入学习 · 新建子分支"
    :description="
      parentBranchTitle
        ? `将基于「${parentBranchTitle}」截至分叉点的压缩历史开启独立会话`
        : '将基于父分支截至分叉点的压缩历史开启独立会话'
    "
    :prevent-close="isPreparing"
    :show-backdrop="false"
    width-class="w-full sm:w-[420px]"
    @update:open="handleOpenChange"
  >
    <div v-if="drawer.anchor" class="space-y-4">
      <!-- 准备态冻结横幅（preparing 期间冻结全部输入与按钮、阻止关闭与重复提交） -->
      <Alert
        v-if="isPreparing"
        variant="info"
        class="items-center"
        data-testid="drawer-preparing-banner"
      >
        <Loader2 :size="16" :stroke-width="1.75" class="shrink-0 animate-spin text-[var(--accent-primary)]" />
        <div class="min-w-0 flex-1 text-xs">
          <p class="font-medium text-[var(--text-primary)]">
            {{ drawer.stageMessage || '正在整理上下文并创建分支…' }}
          </p>
          <p class="mt-0.5 text-[var(--text-secondary)]">
            请稍候，准备完成后将自动进入新子分支。
          </p>
        </div>
      </Alert>

      <!-- 失败提示（保留选文与草稿，不创建空分支） -->
      <Alert v-if="drawer.error" variant="danger" class="items-start text-xs">
        <AlertTriangle :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-danger)]" />
        <div class="min-w-0 flex-1">
          <p class="font-medium">{{ formatErrorDisplay(drawer.error) }}</p>
          <p class="mt-0.5 text-[var(--text-secondary)]">
            已保留您的选文和草稿，未创建空分支，可调整后重试。
          </p>
        </div>
      </Alert>

      <!-- 原文引用块（可展开） -->
      <div class="space-y-1.5">
        <div class="flex items-center justify-between text-xs font-medium text-[var(--text-secondary)]">
          <span class="inline-flex items-center gap-1.5">
            <Quote :size="14" :stroke-width="1.75" class="text-[var(--anchor-line)]" />
            所选父分支原文片段
          </span>
          <button
            v-if="drawer.anchor.exact_text.length > 72"
            type="button"
            class="inline-flex items-center gap-0.5 text-[11px] text-[var(--accent-primary)] hover:underline"
            @click="quoteExpanded = !quoteExpanded"
          >
            <ChevronUp v-if="quoteExpanded" :size="12" />
            <ChevronDown v-else :size="12" />
            {{ quoteExpanded ? '收起' : '展开全部' }}
          </button>
        </div>
        <blockquote
          class="rounded-[var(--radius-md)] border-l-2 border-[var(--anchor-line)] bg-[var(--bg-subtle)] px-3 py-2 text-xs leading-relaxed text-[var(--text-secondary)]"
          :class="quoteExpanded ? 'whitespace-pre-wrap' : 'line-clamp-3'"
        >
          {{ drawer.anchor.exact_text }}
        </blockquote>
      </div>

      <!-- 分支标题 -->
      <div class="space-y-1.5">
        <label class="block text-xs font-medium text-[var(--text-secondary)]">
          子分支标题
        </label>
        <Input
          :model-value="drawer.title"
          :disabled="isPreparing"
          placeholder="留空由辅助模型概括首问，也可手动命名"
          @update:model-value="branchStore.updateChildDrawerField({ title: $event })"
        />
      </div>

      <!-- 模型与思考强度（预选父分支当前组合，改选有效组合后同步全局） -->
      <div class="space-y-1.5">
        <label class="block text-xs font-medium text-[var(--text-secondary)]">
          模型与思考强度
        </label>
        <ModelEffortPicker
          :model="drawer.model"
          :effort="drawer.effort"
          :disabled="isPreparing"
          @update:model="handleModelChange"
          @update:effort="handleEffortChange"
        />
        <p class="text-[11px] text-[var(--text-muted)]">
          选定有效组合后将同步为所有学习树的全局默认值。
        </p>
      </div>

      <!-- 首个问题输入 -->
      <div class="space-y-1.5">
        <label class="block text-xs font-medium text-[var(--text-secondary)]">
          首个问题
        </label>
        <Textarea
          :model-value="drawer.question"
          :rows="5"
          :disabled="isPreparing"
          placeholder="针对上面选中的概念，你想深入弄清什么？"
          @update:model-value="branchStore.updateChildDrawerField({ question: $event })"
          @keydown="
            if ($event.key === 'Enter' && ($event.ctrlKey || $event.metaKey)) {
              $event.preventDefault();
              handleSubmit();
            }
          "
        />
        <p class="text-[11px] text-[var(--text-muted)]">
          Ctrl/Cmd + Enter 快速提交；取消关闭本抽屉不会落库或产生空分支。
        </p>
      </div>
    </div>

    <template #footer>
      <div class="flex items-center justify-end gap-2">
        <Button
          variant="outline"
          size="sm"
          :disabled="isPreparing"
          @click="branchStore.closeChildDrawer()"
        >
          取消
        </Button>
        <Button
          size="sm"
          :disabled="!canSubmit"
          @click="handleSubmit"
        >
          <Loader2 v-if="isPreparing" :size="14" class="animate-spin" />
          <GitBranchPlus v-else :size="14" :stroke-width="1.75" />
          {{ isPreparing ? '正在准备分支…' : '创建并提问' }}
        </Button>
      </div>
    </template>
  </Sheet>
</template>
