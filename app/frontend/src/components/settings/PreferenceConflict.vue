<script setup lang="ts">
import { computed } from 'vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { pushToast } from '@/lib/toast';
import { RESPONSE_VERBOSITY_OPTIONS, useSettingsStore } from '@/stores/settings';
import type { ModelChoice } from '@/types/api';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';

const settings = useSettingsStore();
function name(id: string, model: string) {
  const item = settings.modelsFor(id, 'manage').find((m) => m.id === model);
  return [harnessLabel(id), item?.connection_label, item?.label ?? model]
    .filter(Boolean)
    .join(' · ');
}
function choice(id: string, value?: ModelChoice | null) {
  return value ? [name(id, value.model), value.effort].filter(Boolean).join(' · ') : '未设置';
}
const changes = computed(() => {
  const pending = settings.preferenceConflict;
  const current = settings.accountSettings;
  if (!pending || !current) return '';
  const { patch, origin } = pending;
  const result: string[] = [];
  if (patch.approval_mode) {
    const label = (mode?: string) => mode === 'manual' ? '手动审批' : '自动审批';
    result.push('工具权限：' + label(current.approval_mode) + ' → ' + label(patch.approval_mode));
  }
  if (patch.response_verbosity) {
    const label = (v: string) => RESPONSE_VERBOSITY_OPTIONS.find((o) => o.value === v)?.label;
    result.push(
      '回答篇幅：' + label(current.response_verbosity) + ' → ' + label(patch.response_verbosity),
    );
  }
  if (patch.search_enabled !== undefined)
    result.push(
      '联网搜索：' +
        (current.search_enabled ? '开' : '关') +
        ' → ' +
        (patch.search_enabled ? '开' : '关'),
    );
  for (const field of ['title_config', 'branch_summary', 'configuration_model'] as const) {
    const value = patch[field];
    const now = current[field];
    if (value !== undefined)
      result.push(
        (field === 'title_config'
          ? '自动起标题：'
          : field === 'configuration_model'
            ? '辅助配置模型 · '
            : '长对话自动总结：') +
          choice(now?.harness_id ?? '', now) +
          ' → ' +
          choice(value?.harness_id ?? '', value),
      );
  }
  for (const [id, item] of Object.entries(patch.harness_preferences ?? {})) {
    if (item.default !== undefined)
      result.push(
        harnessLabel(id) +
          ' 默认模型：' +
          choice(id, current.harness_preferences[id]?.default) +
          ' → ' +
          choice(id, item.default),
      );
    if (item.hidden_models) {
      const before = new Set(origin.harness_preferences[id]?.hidden_models);
      const after = new Set(item.hidden_models);
      for (const model of before)
        if (!after.has(model)) result.push('显示模型：' + name(id, model));
      for (const model of after)
        if (!before.has(model)) result.push('隐藏模型：' + name(id, model));
    }
  }
  return result.join('；');
});
async function retry() {
  try {
    await settings.retryPreferences();
  } catch (e) {
    pushToast(e instanceof Error ? e.message : '保存失败，请检查模型和连接。', {
      variant: 'danger',
    });
  }
}
</script>
<template>
  <ConfirmDialog
    :open="true"
    title="设置刚在其他页面修改过"
    description="已加载最新设置。请确认是否还要保存下面这些改动，其他设置不受影响。"
    :detail="changes"
    :danger="false"
    focus-cancel
    :loading="settings.isSavingSettings"
    cancel-label="放弃本次修改"
    confirm-label="重新保存"
    @update:open="settings.preferenceConflict = undefined"
    @confirm="retry"
  />
</template>
