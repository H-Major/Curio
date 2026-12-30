<script setup lang="ts">
import { computed, nextTick, onScopeDispose, ref, watch } from 'vue';
import { ChevronDown, Ellipsis, Search } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import InfoTooltip from '@/components/ui/InfoTooltip.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { pushToast } from '@/lib/toast';
import { sourceKey, sourceNames } from '@/lib/opencode';
import type { HarnessFeatures, ModelCapability } from '@/types/api';

const props = defineProps<{
  harness: string;
  models: ModelCapability[];
  visibilitySummary: string;
  hidden: Set<string>;
  protectedUses: Map<string, string>;
  groupBy: HarnessFeatures['group_by'];
  checking: boolean;
  disabled: boolean;
  loadRemaining: () => Promise<boolean>;
}>();
const emit = defineEmits<{ visibility: [models: ModelCapability[], shown: boolean] }>();
const pending = ref<string>();
const query = ref('');
const visibility = ref<'all' | 'shown' | 'hidden'>('all');
const collapsed = ref(new Set<string>());
const filtering = computed(() => !!query.value.trim() || visibility.value !== 'all');
const groups = computed(() => {
  const matches = new Map<string, ModelCapability[]>();
  const q = query.value.trim().toLocaleLowerCase();
  for (const m of props.models) {
    if (visibility.value !== 'all' && props.hidden.has(m.id) !== (visibility.value === 'hidden'))
      continue;
    const source = props.groupBy !== 'flat' && m.source ? sourceNames[m.source] : '';
    if (
      q &&
      ![m.label, m.connection_label, m.native_id, source].join(' ').toLocaleLowerCase().includes(q)
    )
      continue;
    const key = props.groupBy === 'provider' ? sourceKey(m) : (m.connection_id || m.connection_label || '');
    const group = matches.get(key) ?? [];
    group.push(m);
    matches.set(key, group);
  }
  return Array.from(matches, ([key, models]) => {
    const first = models[0];
    const source = first.source && sourceNames[first.source];
    const alias = first.connection_label || props.harness;
    const name = source && source !== alias ? [alias, source].join(' · ') : alias;
    return {
      key,
      name,
      expanded: filtering.value || !collapsed.value.has(key),
      retained: models.map((m) => props.protectedUses.get(m.id)).filter(Boolean).join('、'),
      models,
    };
  });
});

let disposed = false;
onScopeDispose(() => {
  disposed = true;
});

async function setGroupVisible(key: string, shown: boolean, close: () => void) {
  close();
  if (props.disabled || pending.value !== undefined) return;
  pending.value = key;
  try {
    const complete = await props.loadRemaining();
    await nextTick();
    if (disposed) return;
    if (!complete || props.disabled) {
      pushToast('模型列表尚未就绪，勾选未更改。请稍后再试。', { variant: 'warning' });
      return;
    }
    // Paging updates the parent catalog. Apply the same filters to the new rows.
    const group = groups.value.find((item) => item.key === key);
    if (group) emit('visibility', group.models, shown);
  } finally {
    pending.value = undefined;
  }
}

function toggle(key: string) {
  if (collapsed.value.has(key)) collapsed.value.delete(key);
  else collapsed.value.add(key);
}

// 在长列表中途筛选，也从第一条匹配结果开始看。
const filters = ref<HTMLElement>();
const results = ref<HTMLElement>();
watch(
  [query, visibility],
  () => {
    if (
      filters.value &&
      results.value &&
      results.value.getBoundingClientRect().top < filters.value.getBoundingClientRect().bottom
    ) {
      results.value.scrollIntoView?.({ block: 'start' });
    }
  },
  { flush: 'post' },
);
</script>

<template>
  <div ref="filters" class="sticky top-0 z-[1] bg-[var(--bg-canvas)] py-2">
    <div class="flex items-center gap-2">
      <label
        class="flex min-w-0 flex-1 items-center gap-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 focus-within:border-[var(--accent-primary)]"
      >
        <Search :size="15" class="shrink-0 text-[var(--text-muted)]" />
        <input
          v-model="query"
          type="search"
          placeholder="搜索模型名称或连接"
          :aria-label="'搜索 ' + harness + ' 模型'"
          class="h-9 min-w-0 flex-1 bg-transparent text-sm outline-none"
          :disabled="checking || pending !== undefined"
        />
      </label>
      <select
        v-model="visibility"
        aria-label="按显示状态筛选"
        class="curio-select h-9 pl-2.5 text-sm"
        :disabled="checking || pending !== undefined"
      >
        <option value="all">全部模型</option>
        <option value="shown">已显示</option>
        <option value="hidden">已隐藏</option>
      </select>
    </div>
    <div class="flex items-center justify-end gap-1 px-2 pt-1 text-xs text-[var(--text-secondary)]">
      <span>{{ visibilitySummary }}</span>
      <InfoTooltip
        label="模型显示范围说明"
        text="自动起标题和长对话自动总结仍可使用未勾选的模型。"
      />
    </div>
  </div>
  <div ref="results" class="scroll-mt-24 space-y-4">
    <div v-if="!groups.length" class="py-4 text-center text-sm text-[var(--text-secondary)]">
      没有匹配的模型
      <Button
        size="sm"
        variant="ghost"
        @click="
          query = '';
          visibility = 'all';
        "
        >清除筛选</Button
      >
    </div>
    <section
      v-for="group in groups"
      :key="group.key"
      :aria-label="group.name"
      data-model-group
    >
      <div class="mb-1 flex items-center justify-end gap-2">
        <h4 class="min-w-0 flex-1">
          <button
            type="button"
            class="flex w-full min-w-0 items-center gap-2 py-1.5 text-left text-sm enabled:hover:text-[var(--accent-primary)]"
            :aria-expanded="group.expanded"
            :disabled="checking || filtering"
            @click="toggle(group.key)"
          >
            <ChevronDown
              v-if="!filtering"
              :size="15"
              class="shrink-0 motion-safe:transition-transform"
              :class="{ '-rotate-90': !group.expanded }"
            />
            <span class="min-w-0 font-medium [overflow-wrap:anywhere]">{{ group.name }}</span>
            <span class="ml-auto shrink-0 text-xs text-[var(--text-muted)]"
              >{{ group.models.length }} 个模型</span
            >
          </button>
        </h4>
        <DropdownMenu
          align="right"
          :disabled="disabled || pending !== undefined"
          wrapper-class="shrink-0"
        >
          <template #trigger="{ open }">
            <Button
              variant="ghost"
              size="icon"
              :aria-label="group.name + ' 模型批量操作'"
              :aria-expanded="open"
              aria-haspopup="menu"
              :disabled="disabled || pending !== undefined"
            >
              <PulseDots v-if="pending === group.key" />
              <Ellipsis v-else :size="17" aria-hidden="true" />
            </Button>
          </template>
          <template #default="{ close }">
            <Button
              v-for="shown in [false, true]"
              :key="String(shown)"
              role="menuitem"
              variant="ghost"
              size="sm"
              class="w-full justify-start"
              @click="setGroupVisible(group.key, shown, close)"
            >
              {{ shown ? '一键全部勾选' : '一键取消勾选' }}
            </Button>
            <p v-if="group.retained" class="px-3 py-1 text-xs text-[var(--text-muted)]">
              {{ group.retained }}会保留勾选
            </p>
          </template>
        </DropdownMenu>
      </div>
      <div
        v-if="group.expanded"
        class="divide-y divide-[var(--border-default)] rounded-xl border border-[var(--border-default)]"
      >
        <div v-for="model in group.models" :key="model.id" class="space-y-2 px-3 py-2.5">
          <slot :model="model" />
        </div>
      </div>
    </section>
  </div>
</template>
