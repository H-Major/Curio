<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { AlertTriangle, RefreshCw } from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { useSettingsStore } from '@/stores';
import type { ApiErrorCode } from '@/types/api';

const props = defineProps<{
  choice: { harnessId: string; model: string | null; effort: string | null };
  error?: string;
  unavailable: boolean;
  connectionError?: ApiErrorCode;
  checking: boolean;
  lookupFailed: boolean;
  disabled: boolean;
  hasDefault: boolean;
  readonly?: boolean;
}>();
const emit = defineEmits<{
  switch: [model: string, effort: string | null];
  choose: [];
  check: [];
  useDefault: [];
}>();

const settings = useSettingsStore();
const hidden = computed(() => {
  const { harnessId, model } = props.choice;
  return (
    !!model &&
    settings.accountSettings?.harness_preferences[harnessId]?.hidden_models.includes(model)
  );
});
const ids = ref<string[]>([]);
const failed = ref(false);
const catalog = computed(() => settings.harness(props.choice.harnessId)?.catalog);
const canRecover = computed(
  () =>
    (props.unavailable || !!props.connectionError) &&
    !hidden.value &&
    !props.lookupFailed &&
    !props.checking,
);
watch(
  [
    () => props.choice.harnessId,
    () => props.choice.model,
    () => catalog.value?.revision,
    canRecover,
  ],
  async (_, __, cleanup) => {
    ids.value = [];
    failed.value = false;
    const { harnessId, model } = props.choice;
    if (!model || !catalog.value || !canRecover.value) return;
    let active = true;
    cleanup(() => {
      active = false;
    });
    try {
      let cursor: string | undefined;
      do {
        const page = await settings.queryModels(
          harnessId,
          { recover: model, cursor },
          () => active,
        );
        if (!active || !page) return;
        ids.value.push(...page.models.map((m) => m.id));
        cursor = page.catalog.next_cursor ?? undefined;
      } while (cursor);
    } catch {
      if (active) failed.value = true;
    }
  },
  { immediate: true },
);

const matches = computed(() => {
  const { harnessId, model } = props.choice;
  const candidates = new Set(ids.value);
  return settings
    .modelsFor(harnessId)
    .filter(
      (m) =>
        candidates.has(m.id) &&
        m.id !== model &&
        m.connection_id &&
        m.catalog_state === 'ready' &&
        m.catalog_status !== 'unconfirmed',
    );
});
const compatible = computed(() => {
  const { effort } = props.choice;
  return matches.value.filter(
    (m) => effort === null || (m.supports_effort && m.efforts.some((e) => e.value === effort)),
  );
});
const reason = computed(() => {
  if (props.readonly && !compatible.value.length) return '该体验模型暂不可用，请重新选择或联系分享者。';
  if (props.checking) return '正在检查原连接的模型列表。';
  if (hidden.value) return '所选模型已隐藏，请在设置中重新勾选或换一个模型。';
  if (props.lookupFailed) return '暂时无法核实所选模型，请检查连接。';
  if (props.error) return props.error;
  if (failed.value && !compatible.value.length)
    return '暂时无法核实其他连接上的可用模型，请检查连接。';
  if (matches.value.length && !compatible.value.length)
    return '其他连接上的同一模型不支持原思考强度，请重新选择。';
  if (props.connectionError) {
    const code = props.connectionError;
    if (code !== 'CATALOG_UNAVAILABLE' && Object.hasOwn(DEFAULT_ERROR_MESSAGES, code))
      return DEFAULT_ERROR_MESSAGES[code];
    return '原连接的模型列表更新失败。点击「检查连接」可重新核对所选模型。';
  }
  return '原连接暂时无法提供所选模型。';
});

function connectionName(label?: string | null, id?: string | null) {
  if (!label) return id;
  return compatible.value.some((m) => m.connection_label === label && m.connection_id !== id)
    ? `${label}（${id?.slice(-6)}）`
    : label;
}

function switchConnection(id: string) {
  if (props.disabled || !canRecover.value || !compatible.value.some((m) => m.id === id)) return;
  emit('switch', id, props.choice.effort);
}
</script>

<template>
  <Alert
    variant="warning"
    class="pointer-events-auto flex-col items-stretch gap-2 shadow-[var(--shadow-popover)]"
  >
    <div class="flex items-start gap-2 text-xs">
      <AlertTriangle :size="16" class="shrink-0 text-[var(--status-warning)]" />
      <p class="min-w-0 break-words text-[var(--text-primary)]">
        {{ reason }}{{ compatible.length ? '切换连接会保留原思考强度。' : '' }}草稿已保留。
      </p>
    </div>
    <div
      v-if="compatible.length"
      class="flex max-h-32 flex-col items-start gap-1 overflow-y-auto pl-6"
    >
      <Button
        v-for="target in compatible"
        :key="target.id"
        size="xs"
        class="h-auto max-w-full justify-start py-1 text-left whitespace-normal [overflow-wrap:anywhere]"
        :disabled="disabled"
        @click="switchConnection(target.id)"
      >
        切换到 {{ connectionName(target.connection_label, target.connection_id) }} ·
        {{ target.label }} ·
        {{ target.efforts.find((e) => e.value === choice.effort)?.label ?? '默认思考强度' }}
      </Button>
    </div>
    <div class="flex flex-wrap items-center gap-2 pl-6">
      <Button variant="outline" size="xs" :disabled="disabled" @click="emit('choose')">
        重新选择模型
      </Button>
      <Button
        variant="outline"
        size="xs"
        :disabled="readonly || checking || disabled"
        @click="emit('check')"
      >
        <RefreshCw :size="12" :stroke-width="1.75" />
        {{ checking ? '检查中…' : '检查连接' }}
      </Button>
      <Button
        v-if="hasDefault"
        variant="subtle"
        size="xs"
        :disabled="disabled"
        @click="emit('useDefault')"
      >
        改用默认模型
      </Button>
    </div>
  </Alert>
</template>
