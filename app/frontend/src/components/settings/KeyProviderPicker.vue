<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import { Check, ChevronDown } from 'lucide-vue-next';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import ProviderIcon from './KeyProviderIcon.vue';
import type { KeyProvider } from '@/types/apiKeys';

const props = defineProps<{
  providers: KeyProvider[];
  choice?: KeyProvider;
  disabled?: boolean;
  readonly?: boolean;
}>();
const emit = defineEmits<{ choose: [id: string] }>();
const search = ref('');
const filter = ref<HTMLInputElement>();
const choices = computed(() =>
  props.providers.filter((p) =>
    (p.name + ' ' + p.id).toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
);
function opening() {
  search.value = '';
  void nextTick(() => filter.value?.focus());
}
function choose(id: string) {
  if (!props.disabled && !props.readonly) emit('choose', id);
}
</script>
<template>
  <DropdownMenu
    wrapper-class="w-full"
    class="w-full min-w-0"
    :disabled="disabled || readonly"
    @opening="opening"
  >
    <template #trigger="{ open }">
      <button
        type="button"
        aria-label="选择供应商"
        aria-haspopup="menu"
        :aria-expanded="open"
        :disabled="disabled || readonly"
        class="curio-input flex h-10 w-full items-center gap-2 px-2 text-left"
      >
        <ProviderIcon
          v-if="choice"
          :provider="choice.id"
          :name="choice.name"
          :base-url="choice.url"
        />
        <span class="min-w-0 flex-1 truncate">{{ choice?.name ?? '请选择供应商' }}</span>
        <ChevronDown v-if="!readonly" :size="15" />
      </button>
    </template>
    <template #default="{ close }">
      <input
        ref="filter"
        v-model="search"
        aria-label="搜索供应商"
        placeholder="搜索供应商"
        class="curio-input mb-1 h-9 w-full px-2"
        @keydown.enter.prevent="choices[0] && (choose(choices[0].id), close())"
        @keydown.esc.stop="close"
      />
      <div class="max-h-[min(54dvh,420px)] overflow-y-auto">
        <button
          v-for="p in choices"
          :key="p.id"
          type="button"
          role="menuitem"
          class="flex w-full cursor-pointer items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-left hover:bg-[var(--bg-subtle)]"
          @click="
            choose(p.id);
            close();
          "
        >
          <ProviderIcon :provider="p.id" :name="p.name" :base-url="p.url" />{{ p.name
          }}<Check v-if="p.id === choice?.id" :size="14" />
        </button>
        <p v-if="!choices.length" class="meta p-2">没有匹配的供应商</p>
      </div>
    </template>
  </DropdownMenu>
</template>
