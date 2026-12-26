<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { recoverRead } from '@/lib/readRecovery';
import { useSettingsStore } from '@/stores/settings';

const props = withDefaults(defineProps<{ harnessId?: string; searchable?: boolean }>(), {
  searchable: true,
});
// Static lists (including the public preview) have no account or paged catalog.
const settings = computed(() => (props.harnessId ? useSettingsStore() : null));
const page = computed(() => settings.value?.harness(props.harnessId)?.catalog);
const keyword = ref('');
const matches = ref<Set<string>>();
const after = ref<string | null>(null);
const next = computed(() => (keyword.value ? after.value : page.value?.next_cursor));
const busy = ref(false);
const loadingAll = ref(false);
const failed = ref(false);
const end = ref<HTMLElement>();
let sequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let observer: IntersectionObserver | undefined;

function visible(id: string) {
  return !matches.value || matches.value.has(id);
}

async function load(cursor?: string, all = false) {
  const id = props.harnessId;
  if (!id || !settings.value || !page.value || busy.value) return;
  const request = ++sequence;
  const q = keyword.value;
  busy.value = true;
  failed.value = false;
  try {
    const store = settings.value;
    const current = () => request === sequence;
    const query = { q: q || undefined, cursor, ...(all ? { limit: 200 } : {}) };
    const read = () => store.queryModels(id, query, current);
    const result = all ? await read() : await recoverRead(read, current);
    if (!current() || !result) return;
    if (q) {
      const ids = cursor && matches.value ? matches.value : new Set<string>();
      for (const model of result.models) ids.add(model.id);
      matches.value = ids;
      after.value = result.catalog.next_cursor;
    }
    return true;
  } catch {
    if (request === sequence) failed.value = true;
  } finally {
    if (request === sequence) busy.value = false;
  }
}

// Only an explicit group action needs the full result of the current search.
async function loadRemaining() {
  if (busy.value || loadingAll.value || (keyword.value && !matches.value)) return false;
  loadingAll.value = true;
  try {
    while (next.value) {
      const cursor = next.value;
      if (!(await load(cursor, true)) || next.value === cursor) return false;
    }
    return true;
  } finally {
    loadingAll.value = false;
  }
}

watch([keyword, () => props.harnessId, () => page.value?.revision], () => {
  sequence++;
  clearTimeout(timer);
  busy.value = failed.value = false;
  after.value = null;
  matches.value = undefined;
  if (keyword.value) timer = setTimeout(() => void load(), 180);
});
watch(
  [end, next],
  ([el, cursor]) => {
    observer?.disconnect();
    if (!el || !cursor || typeof IntersectionObserver === 'undefined') return;
    observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !loadingAll.value && !failed.value && cursor === next.value)
        void load(cursor);
    });
    observer.observe(el);
  },
  { flush: 'post' },
);
onScopeDispose(() => {
  sequence++;
  observer?.disconnect();
  clearTimeout(timer);
});
</script>

<template>
  <input
    v-if="
      searchable &&
      page &&
      (!page.complete || keyword || (settings?.harness(harnessId)?.models.length ?? 0) > 20)
    "
    v-model="keyword"
    :disabled="loadingAll"
    type="search"
    class="curio-input h-8 w-full min-w-0 px-2.5 text-sm"
    aria-label="搜索模型"
    placeholder="搜索模型名称或 ID"
    autocomplete="off"
    maxlength="1024"
    @keydown.enter.prevent.stop
    @keydown.space.stop
  />
  <slot
    :visible="visible"
    :loadRemaining="loadRemaining"
    :loadingAll="loadingAll"
    :pending="busy || loadingAll || (!!keyword && !matches)"
  />
  <p v-if="matches?.size === 0 && !busy" class="p-2 text-xs text-[var(--text-muted)]">
    没有匹配的模型
  </p>
  <button
    v-if="next || failed || busy"
    ref="end"
    type="button"
    class="w-full rounded-md p-2 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
    :disabled="busy"
    @click="load(next || undefined)"
  >
    <span
      v-if="busy"
      role="status"
      aria-label="正在读取模型"
      class="flex h-5 items-center justify-center"
    >
      <PulseDots />
    </span>
    <template v-else>{{ failed ? '读取失败，重试' : '加载更多模型' }}</template>
  </button>
</template>
