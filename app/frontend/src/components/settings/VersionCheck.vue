<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores/settings';
import { useAuthStore } from '@/stores/auth';
import type { Qualification } from '@/composables/useAcceptance';

const props = defineProps<{ harnessId: string; qualification: Qualification; disabled: boolean }>();
const emit = defineEmits<{ start: [version: string, adapter?: string]; changed: [] }>();
const settings = useSettingsStore();
const auth = useAuthStore();
const version = ref('');
const adapter = ref('');
const target = computed(() => version.value.trim() || props.qualification.current_version);
const limits = computed(() => [props.qualification.min_version, props.qualification.max_version]);
const result = ref('');
const checking = ref(false);
let generation = 0;
watch(
  [
    target,
    () => limits.value[0],
    () => limits.value[1],
    () => props.qualification.execution_id,
    () => settings.accountSettings?.settings_revision,
  ],
  () => {
    generation++;
    result.value = '';
  },
);
async function check() {
  const current = generation;
  if (!target.value || checking.value) return;
  checking.value = true;
  result.value = '';
  try {
    const inside = await auth.client.managementRequest<boolean>(
      'harness.manage',
      '/admin/harness-qualifications/compare',
      {
        method: 'POST',
        body: {
          harness_id: props.harnessId,
          version: target.value,
          settings_revision: settings.accountSettings?.settings_revision,
        },
      },
    );
    if (typeof inside !== 'boolean') throw new Error();
    if (current === generation) {
      result.value = inside ? '在区间内，默认兼容' : '未确认在区间内，建议单独验收';
      if (target.value === props.qualification.current_version) emit('changed');
    }
  } catch {
    if (current === generation) result.value = '无法判断，请检查辅助配置模型或重新尝试';
  } finally {
    checking.value = false;
  }
}
</script>

<template>
  <div class="space-y-2">
    <p class="meta">
      当前版本 {{ qualification.current_version || '未选择' }}
      <template v-if="qualification.adapter_version">
        · ACP {{ qualification.adapter_version }}</template
      >
      <template v-if="limits.every(Boolean)">
        · 默认兼容区间 {{ limits[0] }} 至 {{ limits[1] }}（含两端）</template
      >
      <template v-else> · 暂无可比较的验收区间</template>
    </p>
    <form
      class="flex flex-wrap items-center gap-2"
      @submit.prevent="
        !disabled && version.trim() && emit('start', version.trim(), adapter.trim() || undefined)
      "
    >
      <input
        v-model="version"
        aria-label="指定版本号"
        maxlength="128"
        placeholder="输入版本号"
        class="h-8 w-36 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-xs"
      />
      <input
        v-if="qualification.paired"
        v-model="adapter"
        aria-label="ACP 版本号"
        maxlength="128"
        placeholder="ACP 版本，默认最新"
        class="h-8 w-40 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-xs"
      />
      <Button type="submit" size="sm" :disabled="disabled || !version.trim()">指定版本验收</Button>
      <Button
        v-if="settings.globalSettings.configuration_model"
        type="button"
        size="sm"
        variant="ghost"
        :disabled="!limits.every(Boolean) || !target || checking"
        @click="check"
      >
        {{ checking ? '判断中…' : '判断版本区间' }}
      </Button>
    </form>
    <p v-if="result" class="meta" role="status">辅助配置模型判断 {{ target }} {{ result }}</p>
  </div>
</template>
