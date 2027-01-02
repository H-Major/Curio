<script setup lang="ts">
import { nextTick, ref, watch, type Component } from 'vue';
import { Plus, X } from 'lucide-vue-next';

const props = defineProps<{
  id: string;
  items: { id: string; label: string; icon: Component; dirty: boolean; side?: boolean }[];
  selected: string;
  mobile?: boolean;
  saving: boolean;
}>();
const emit = defineEmits<{ select: [id: string]; close: []; add: [] }>();
const strip = ref<HTMLElement>();
const compact = ref(new Set<string>());

// 从图标占用的最小宽度开始，优先保留当前项的完整名称。隐藏的文字仍可测量。
function fit() {
  const row = strip.value;
  if (!row) return;
  const entries = [...row.querySelectorAll<HTMLElement>('[data-tab]')];
  const labels = entries.map((entry) => entry.querySelector<HTMLElement>('[data-label]')!);
  let space =
    row.parentElement!.clientWidth -
    (row.nextElementSibling?.clientWidth ?? 0) -
    4 -
    Math.max(0, entries.length - 1) * 4;
  entries.forEach((entry, i) => {
    space -= entry.offsetWidth - labels[i].offsetWidth;
  });
  const hidden = new Set<string>();
  const active = props.items.findIndex((item) => item.id === props.selected);
  const order = [...entries.keys()].filter((i) => i !== active);
  if (active >= 0) order.unshift(active);
  for (const i of order) {
    const width = labels[i].scrollWidth;
    if (width <= space) space -= width;
    else hidden.add(props.items[i].id);
  }
  compact.value = hidden;
  void nextTick(() => {
    const entry = entries[active];
    if (!entry) return;
    const left = entry.offsetLeft;
    if (left < row.scrollLeft) row.scrollLeft = left;
    else if (left + entry.offsetWidth > row.scrollLeft + row.clientWidth)
      row.scrollLeft = left + entry.offsetWidth - row.clientWidth;
  });
}
watch(strip, (el, _, cleanup) => {
  if (!el || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(fit);
  observer.observe(el.parentElement!);
  cleanup(() => observer.disconnect());
});
watch(() => [props.items, props.selected, props.mobile], fit, { flush: 'post' });

function scrollTabs(event: WheelEvent) {
  const row = strip.value;
  if (!row || event.deltaX || event.ctrlKey || row.scrollWidth <= row.clientWidth) return;
  event.preventDefault();
  row.scrollLeft += event.deltaY;
}
function focusCurrent() {
  void nextTick(() => strip.value?.querySelector<HTMLElement>('[aria-selected="true"]')?.focus());
}
function move(event: KeyboardEvent) {
  const count = props.items.length;
  const current = props.items.findIndex((item) => item.id === props.selected);
  const index = {
    ArrowRight: (current + 1) % count,
    ArrowLeft: (current + count - 1) % count,
    Home: 0,
    End: count - 1,
  }[event.key];
  if (index === undefined) return;
  event.preventDefault();
  emit('select', props.items[index].id);
  focusCurrent();
}
defineExpose({ focusCurrent });
</script>

<template>
  <div class="flex min-w-0 items-center gap-1">
    <div
      ref="strip"
      role="tablist"
      aria-label="右侧栏选项卡"
      class="relative flex min-w-0 gap-1 overflow-x-auto overscroll-x-contain [scrollbar-width:none]"
      @keydown="move"
      @wheel="scrollTabs"
    >
      <div
        v-for="item in items"
        :key="item.id"
        data-tab
        class="flex shrink-0 items-center rounded-[var(--workspace-control-radius)] transition-colors"
        :class="
          item.id === selected
            ? 'bg-[color-mix(in_srgb,var(--bg-sidebar-selected),var(--text-primary)_10%)] text-[var(--text-primary)]'
            : 'bg-[var(--bg-sidebar-selected)] text-[var(--text-secondary)] hover:bg-[color-mix(in_srgb,var(--bg-sidebar-selected),var(--text-primary)_5%)]'
        "
      >
        <button
          :id="id + item.id"
          role="tab"
          type="button"
          :aria-label="item.label + (item.dirty ? '，有未保存的修改' : '')"
          :aria-selected="item.id === selected"
          :aria-controls="id + 'panel'"
          :tabindex="item.id === selected ? 0 : -1"
          :title="item.label"
          class="relative flex cursor-pointer items-center justify-center rounded-[inherit] font-medium whitespace-nowrap focus-visible:-outline-offset-2 focus-visible:outline-current"
          :class="mobile ? 'h-9 px-2.5 text-sm' : 'h-8 px-2 text-xs'"
          @click="emit('select', item.id)"
        >
          <component :is="item.icon" :size="16" :stroke-width="1.75" aria-hidden="true" />
          <span data-label class="overflow-hidden" :class="{ 'w-0': compact.has(item.id) }">
            <span class="pl-1.5">{{ item.label }}</span>
          </span>
          <span
            v-if="item.dirty"
            class="absolute top-1 right-0.5 size-1.5 rounded-full bg-current"
          />
        </button>
        <button
          v-if="item.id === selected && (item.id !== 'new' || items.length > 1)"
          type="button"
          class="mr-0.5 flex cursor-pointer items-center justify-center rounded-[var(--workspace-control-radius)] hover:bg-[var(--bg-surface)] focus-visible:outline-current disabled:opacity-50"
          :class="mobile ? 'size-8' : 'size-6'"
          :aria-label="item.side ? '关闭并删除此侧聊' : '关闭标签页「' + item.label + '」'"
          :title="item.side ? '关闭并删除此侧聊' : saving ? '正在保存' : '关闭标签页'"
          :disabled="saving"
          @click="
            emit('close');
            focusCurrent();
          "
        >
          <X :size="14" aria-hidden="true" />
        </button>
      </div>
    </div>
    <button
      type="button"
      aria-label="新建标签页"
      title="新建标签页"
      class="flex shrink-0 cursor-pointer items-center justify-center rounded-[var(--workspace-control-radius)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
      :class="mobile ? 'size-9' : 'size-8'"
      @click="
        emit('add');
        focusCurrent();
      "
    >
      <Plus :size="17" :stroke-width="1.75" aria-hidden="true" />
    </button>
  </div>
</template>
