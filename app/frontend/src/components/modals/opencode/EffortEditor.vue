<script setup lang="ts">
import { computed, ref } from 'vue';
import { Check, Plus } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { effortPattern, effortPresets, openCodeUses } from '@/lib/opencode';
import { useSettingsStore } from '@/stores';
import type { ModelCapability } from '@/types/api';

const props = defineProps<{ model: ModelCapability; disabled: boolean; harnessId?: string }>();
const emit = defineEmits<{ close: []; save: [efforts: string[] | null] }>();
const settings = useSettingsStore();
const initial = props.model.efforts.map((e) => e.value);
const automatic = props.model.original_efforts ?? initial;
const selected = ref([...initial]);
const choices = ref([...new Set([...automatic, ...initial, ...effortPresets])]);
const custom = ref('');
const sourceName = {
  manual: '手动设置',
  native: '模型自带',
  imported: '本机导入',
  fallback: '内置默认',
};
const source = computed(() => sourceName[props.model.effort_source ?? 'native']);
const inUse = computed(() => {
  const h = props.harnessId;
  if (!h) return openCodeUses(settings.globalSettings).filter(u => u.id === props.model.id && u.effort);
  const s = settings.accountSettings;
  const uses = [
    { label: '默认模型', value: s?.harness_preferences[h]?.default },
    { label: '自动起标题', value: s?.title_config?.harness_id === h ? s.title_config : null },
    { label: '长对话自动总结', value: s?.branch_summary?.harness_id === h ? s.branch_summary : null },
  ];
  return uses.flatMap(({label, value}) => value?.model === props.model.id && value.effort
    ? [{label, effort: value.effort}] : []);
});
const conflict = computed(() =>
  inUse.value.filter((u) => !selected.value.includes(u.effort!)).map((u) => u.label),
);
const invalid = computed(() => {
  const name = custom.value.trim();
  if (name && !effortPattern.test(name))
    return '只能用英文字母、数字、点、短横线或下划线，且以字母或数字开头。';
  if (selected.value.includes(name)) return '这个强度已经选过了。';
  if (selected.value.length > 32 || (name && selected.value.length === 32))
    return '每个模型最多设置 32 个强度选项。';
  return '';
});
const sameAsAuto = computed(() => selected.value.join() === automatic.join());
const changed = computed(
  () =>
    selected.value.join() !== initial.join() ||
    (sameAsAuto.value && props.model.effort_source === 'manual'),
);

function toggle(name: string) {
  if (selected.value.includes(name)) selected.value = selected.value.filter((n) => n !== name);
  else selected.value = choices.value.filter((n) => n === name || selected.value.includes(n));
}

function add() {
  const name = custom.value.trim();
  if (!name || invalid.value || props.disabled) return;
  if (!choices.value.includes(name)) choices.value.push(name);
  toggle(name);
  custom.value = '';
}

function restore() {
  selected.value = [...automatic];
  custom.value = '';
}
</script>

<template>
  <section
    aria-label="配置思考强度"
    class="w-full min-w-0 space-y-2.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3"
    @keydown.esc.stop="!disabled && emit('close')"
  >
    <div class="flex flex-wrap items-baseline justify-between gap-1">
      <strong class="font-medium">可选的思考强度</strong>
      <span class="text-[var(--text-muted)]">来源：{{ source }}</span>
    </div>
    <div class="flex flex-wrap gap-1.5">
      <Button
        v-for="name in choices"
        :key="name"
        size="xs"
        :aria-pressed="selected.includes(name)"
        :variant="selected.includes(name) ? 'subtle' : 'outline'"
        class="h-auto min-h-7 max-w-full whitespace-normal"
        :disabled="disabled || name === 'default'"
        @click="toggle(name)"
      >
        <Check v-if="selected.includes(name)" :size="12" />
        <span class="break-all">{{ name === 'default' ? 'default（默认）' : name }}</span>
      </Button>
    </div>
    <div class="flex gap-2">
      <input
        v-model="custom"
        type="text"
        maxlength="64"
        autocomplete="off"
        aria-label="新增思考强度"
        placeholder="输入自定义强度名，如 minimal"
        class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1"
        :disabled="disabled"
        @keydown.enter.prevent="add"
      />
      <Button
        size="xs"
        variant="outline"
        :disabled="disabled || !custom.trim() || !!invalid"
        @click="add"
      >
        <Plus :size="12" /> 添加
      </Button>
    </div>
    <p v-if="invalid" role="alert" class="text-[var(--status-warning)]">{{ invalid }}</p>
    <p v-else-if="conflict.length" role="alert" class="text-[var(--status-warning)]">
      想取消的强度正在被「{{ conflict.join('、') }}」使用，请先去那边换掉。
    </p>
    <p v-else class="leading-relaxed text-[var(--text-secondary)]">
      default 表示使用模型默认强度。添加的其他名称会原样发给服务商，不支持的值可能会被忽略或报错。
    </p>
    <div class="flex flex-wrap items-center gap-1">
      <Button
        size="xs"
        variant="ghost"
        :disabled="disabled || (sameAsAuto && !custom)"
        @click="restore"
      >
        恢复默认列表
      </Button>
      <span class="flex-1" />
      <Button size="xs" variant="ghost" :disabled="disabled" @click="emit('close')">取消</Button>
      <Button
        size="xs"
        :disabled="disabled || !changed || !!invalid || !!custom.trim() || !!conflict.length"
        @click="emit('save', sameAsAuto ? null : selected)"
        >保存</Button
      >
    </div>
  </section>
</template>
