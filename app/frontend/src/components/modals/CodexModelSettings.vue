<script setup lang="ts">
import { computed } from 'vue';
import { ArrowUp } from 'lucide-vue-next';
import HarnessSection from '@/components/settings/HarnessSection.vue';
import Button from '@/components/ui/Button.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';

defineProps<{ waiting?: boolean }>();
const emit = defineEmits<{ connection: [] }>();
const settings = useSettingsStore();
const models = computed(() =>
  settings.allModels.map((model) => {
    const roles = [];
    if (model.id === settings.savedDefaultModel) roles.push('默认');
    else if (model.id === settings.globalSettings.model) roles.push('待选强度');
    if (model.id === settings.globalSettings.auxiliary_model) roles.push('标题辅助');
    return { ...model, roles, visible: !settings.isModelHidden(model.id) };
  }),
);

async function save(promise: Promise<void>) {
  try {
    await promise;
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '模型设置保存失败', { variant: 'danger' });
  }
}

async function changeVisibility(id: string, event: Event) {
  const input = event.target as HTMLInputElement;
  await save(settings.setModelVisible(id, input.checked));
  input.checked = !settings.isModelHidden(id);
}
</script>

<template>
  <HarnessSection name="models" :waiting="waiting" class="text-[var(--text-primary)]" data-testid="codex-model-settings">
    <div
      v-if="!models.length"
      class="space-y-3 rounded-lg border border-dashed border-[var(--border-default)] px-4 py-10 text-center text-xs"
    >
      <p class="text-[var(--text-secondary)]">暂无模型，请登录 Codex 后重新检测。</p>
      <Button variant="outline" size="sm" @click="emit('connection')">
        前往连接 <ArrowUp :size="13" />
      </Button>
    </div>
    <template v-else>
      <div class="space-y-2">
        <h4 class="text-sm font-semibold">默认模型与思考强度</h4>
        <ModelEffortPicker
          stacked
          :model="settings.globalSettings.model"
          :effort="settings.globalSettings.effort"
          :disabled="settings.isSavingSettings"
          @update:model="save(settings.selectGlobalModel($event))"
          @update:effort="save(settings.selectGlobalEffort($event))"
        />
        <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
          保存后用于新建根节点和切换创建目标时的初始选择，已有节点保持各自的组合。
        </p>
      </div>

      <fieldset class="min-w-0 space-y-2">
        <legend class="text-sm font-semibold text-[var(--text-primary)]">
          展示的模型
          <span class="ml-1 text-xs font-normal text-[var(--text-muted)]">
            {{ settings.availableModels.length }} / {{ models.length }}
          </span>
        </legend>
        <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
          勾选范围用于问答和标题，分支摘要可选全部模型。隐藏默认模型前请先改选，标题辅助模型可在「模型与搜索」中更换。
        </p>
        <div
          class="divide-y divide-[var(--border-default)] overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-default)]"
        >
          <label
            v-for="model in models"
            :key="model.id"
            class="flex items-center gap-2.5 px-3 py-2 text-xs"
            :class="
              model.roles.length
                ? 'bg-[var(--bg-canvas)]'
                : 'cursor-pointer hover:bg-[var(--bg-subtle)]'
            "
          >
            <input
              type="checkbox"
              :data-testid="`model-visible-${model.id}`"
              :checked="model.visible"
              :disabled="settings.isSavingSettings || (model.visible && model.roles.length > 0)"
              :aria-label="`展示 ${model.label}`"
              class="size-3.5 shrink-0 cursor-pointer accent-[var(--accent-primary)] disabled:cursor-not-allowed"
              @change="changeVisibility(model.id, $event)"
            />
            <span
              class="min-w-0 flex-1 break-all"
              :class="model.visible ? 'text-[var(--text-primary)]' : 'text-[var(--text-muted)]'"
            >
              {{ model.label }}
            </span>
            <span v-if="!model.available" class="text-[var(--text-muted)]">不可用</span>
            <span
              v-for="role in model.roles"
              :key="role"
              class="shrink-0 rounded bg-[var(--accent-primary-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-primary)]"
              >{{ role }}</span
            >
          </label>
        </div>
      </fieldset>
    </template>
  </HarnessSection>
</template>
