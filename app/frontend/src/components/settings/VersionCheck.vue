<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores/settings';
import { useAuthStore } from '@/stores/auth';
import type {
  Qualification,
  AcceptanceComponent,
  ComponentUpdate,
} from '@/composables/useAcceptance';

const props = defineProps<{
  harnessId: string;
  qualification: Qualification;
  part?: AcceptanceComponent;
  disabled: boolean;
}>();
const emit = defineEmits<{ start: [version: string]; changed: [] }>();
const settings = useSettingsStore();
const auth = useAuthStore();
const version = defineModel<string>({ default: '' });
const subject = computed(() => props.part ?? props.qualification);
const update = ref<ComponentUpdate>();
const searching = ref(false);
const target = computed(
  () => version.value.trim() || subject.value.current_version || update.value?.local_version,
);
const limits = computed(() => [subject.value.min_version, subject.value.max_version]);
const lookupError = ref('');
let request = 0;
watch(
  () =>
    [
      props.harnessId,
      props.part?.id,
      subject.value.current_version,
      props.qualification.execution_id,
    ] as const,
  (now, previous) => {
    if (now.every((v, i) => v === previous[i])) return;
    request++;
    update.value = undefined;
    searching.value = false;
    lookupError.value = '';
  },
);
async function discover() {
  if (!props.part || searching.value) return;
  const token = ++request;
  searching.value = true;
  lookupError.value = '';
  try {
    const data = await auth.client.managementRequest<ComponentUpdate>(
      'harness.manage',
      '/admin/harness-qualifications/components/check',
      { method: 'POST', body: { harness_id: props.harnessId, component_id: props.part.id } },
    );
    if (token !== request) return;
    update.value = data;
    lookupError.value = data.errors
      .map(
        (reason) =>
          ({
            runner_update: '验收服务需要更新，请在服务电脑运行 ./scripts/linux/setup.sh',
            sandbox_off: '请开启沙箱后再检测本机版本',
            file_mismatch: '本机文件发生变化，请重新检测',
            source_unavailable: '暂时无法查询官方版本，请稍后重试',
          })[reason] ?? '本次检测未完成',
      )
      .join('。');
  } catch {
    if (token === request) lookupError.value = '无法检查更新，请重试';
  } finally {
    if (token === request) searching.value = false;
  }
}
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
          component_id: props.part?.id,
          version: target.value,
          settings_revision: settings.accountSettings?.settings_revision,
        },
      },
    );
    if (typeof inside !== 'boolean') throw new Error();
    if (current === generation) {
      result.value = props.part
        ? inside
          ? '在组件区间内'
          : '未确认在组件区间内'
        : inside
          ? '在区间内，默认兼容'
          : '未确认在区间内，建议单独验收';
      if (!props.part && target.value === props.qualification.current_version) emit('changed');
    }
  } catch {
    if (current === generation) result.value = '无法判断，请检查辅助配置模型或重新尝试';
  } finally {
    checking.value = false;
  }
}
</script>

<template>
  <div
    class="space-y-2"
    :class="part && 'border-t border-[var(--border-default)] pt-3'"
    :role="part ? 'group' : undefined"
    :aria-label="part?.label"
  >
    <div v-if="part" class="flex flex-wrap items-center gap-2">
      <strong class="font-medium">{{ part.label }}</strong>
      <Button size="sm" variant="outline" :disabled="disabled || searching" @click="discover">{{
        searching ? '正在检测…' : '检查更新'
      }}</Button>
    </div>
    <p class="meta">
      当前版本 {{ subject.current_version || '未选择' }}
      <template v-if="limits.every(Boolean)">
        · {{ part ? '兼容区间' : '默认兼容区间' }} {{ limits[0] }} 至
        {{ limits[1] }}（含两端）</template
      >
      <template v-else> · 暂无可比较的验收区间</template>
    </p>
    <div v-if="update" class="meta flex flex-wrap items-center gap-2" role="status">
      <span
        v-if="!update.errors.includes('sandbox_off') && !update.errors.includes('file_mismatch')"
        >本机 {{ update.local_version || '未找到' }}</span
      >
      <Button
        v-if="update.local_version && update.local_version !== subject.current_version"
        size="xs"
        variant="ghost"
        :disabled="disabled"
        @click="version = update.local_version"
        >选择本机版本</Button
      >
      <span v-if="update.latest_version">官方最新版 {{ update.latest_version }}</span>
      <span v-if="update.update_available === false">已是最新或更高版本</span>
      <Button
        v-if="
          update.latest_version &&
          update.latest_version !== subject.current_version &&
          update.latest_version !== update.local_version
        "
        size="xs"
        variant="subtle"
        :disabled="disabled"
        @click="version = update.latest_version"
        >选择最新版</Button
      >
    </div>
    <p v-if="lookupError" role="alert" class="meta">{{ lookupError }}</p>
    <form
      class="flex flex-wrap items-center gap-2"
      @submit.prevent="!disabled && (part || version.trim()) && emit('start', version.trim())"
    >
      <input
        v-model="version"
        :aria-label="part ? part.label + ' 目标版本' : '指定版本号'"
        maxlength="128"
        :disabled="!!part && disabled"
        :placeholder="part ? '默认 ' + (part.current_version || '本机版本') : '输入版本号'"
        class="h-8 w-36 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-xs"
      />
      <Button v-if="!part" type="submit" size="sm" :disabled="disabled || !version.trim()"
        >指定版本验收</Button
      >
      <Button
        v-else-if="version.trim()"
        size="xs"
        variant="ghost"
        :disabled="disabled"
        @click="version = ''"
        >恢复默认</Button
      >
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
