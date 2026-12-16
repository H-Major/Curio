<script setup lang="ts">
import { computed, ref } from 'vue';
import { useSettingsStore } from '@/stores';
import { pushToast } from '@/lib/toast';
const settings = useSettingsStore();
const current = computed(() => settings.globalSettings.branch_summary);
const harness = ref(current.value?.harness_id ?? settings.activeHarnessId);
async function update(model: string) {
  try {
    await settings.patchGlobalSettings({
      branch_summary: model ? { harness_id: harness.value, model } : null,
    });
  } catch (e) {
    pushToast(e instanceof Error ? e.message : '摘要配置失败', { variant: 'danger' });
    harness.value = current.value?.harness_id ?? settings.activeHarnessId;
  }
}
</script>
<template>
  <section class="space-y-2 py-3 text-sm">
    <h3 class="font-medium">分支摘要</h3>
    <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
      新建子分支时，所选服务将接收分叉来源轮之前的历史原文。没有更早历史时跳过。会话重建使用本轮问答模型。
    </p>
    <div class="flex flex-wrap gap-2">
      <select
        v-model="harness"
        aria-label="摘要 Harness"
        class="rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
      >
        <option v-for="id in settings.availableHarnessIds" :key="id" :value="id">
          {{ id === 'codex' ? 'Codex' : id }}
        </option>
      </select>
      <select
        :value="current?.harness_id === harness ? current.model : ''"
        aria-label="分支摘要模型"
        class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
        :disabled="settings.isSavingSettings"
        @change="update(($event.target as HTMLSelectElement).value)"
      >
        <option value="">未设置</option>
        <option
          v-for="model in settings.harness(harness)?.models"
          :key="model.id"
          :value="model.id"
          :disabled="!model.available"
        >
          {{ model.label }}
        </option>
      </select>
      <button v-if="current" class="text-xs" @click="update('')">清空</button>
    </div>
    <p v-if="current && current.harness_id !== harness" class="text-xs">
      选择模型后保存，当前仍使用 {{ current.harness_id }} · {{ current.model }}
    </p>
  </section>
</template>
