<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { ArrowLeft, Check, CircleUserRound, Cpu, PlugZap } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
import type { ResponseVerbosity } from '@/types/api';
import { demoHarnesses } from './harnesses';

defineProps<{ mobile: boolean }>();
const emit = defineEmits<{ back: [] }>();
const verbosity = defineModel<ResponseVerbosity>('verbosity', { required: true });
const pages = [
  { title: '我的账号', icon: CircleUserRound },
  { title: '模型与搜索', icon: Cpu },
  { title: 'Harness 设置', icon: PlugZap },
];
const page = ref(pages[0]);
const back = ref<HTMLButtonElement>();
onMounted(() => back.value?.focus({ preventScroll: true }));
</script>

<template>
  <section
    aria-label="设置"
    class="absolute inset-0 z-20 flex bg-[var(--bg-canvas)] text-sm"
    :class="{ 'flex-col': mobile }"
  >
    <div
      class="shrink-0 bg-[var(--bg-sidebar)] p-2"
      :class="mobile ? 'border-b' : 'w-[min(260px,30%)] border-r'"
    >
      <button ref="back" class="mb-2" @click="emit('back')">
        <ArrowLeft :size="18" />返回对话
      </button>
      <nav aria-label="设置分类" :class="{ 'flex overflow-x-auto': mobile }">
        <button
          v-for="item in pages"
          :key="item.title"
          :aria-current="page.title === item.title ? 'page' : undefined"
          :class="mobile ? 'flex-1 justify-center text-xs' : 'w-full'"
          @click="page = item"
        >
          <component :is="item.icon" v-if="!mobile" :size="18" />{{ item.title }}
        </button>
      </nav>
    </div>
    <div class="min-w-0 flex-1 overflow-y-auto overscroll-contain">
      <div class="mx-auto max-w-2xl" :class="mobile ? 'p-5' : 'p-10'">
        <h2 class="mb-6 border-b pb-4 text-xl font-semibold">{{ page.title }}</h2>
        <div v-if="page.title === '我的账号'" class="flex items-center gap-4">
          <span
            class="grid size-12 place-items-center rounded-full bg-[var(--accent-primary)] text-lg text-[var(--accent-primary-foreground)]"
            >D</span
          >
          <div>
            demo@example.com
            <p>演示账号</p>
          </div>
        </div>
        <template v-else-if="page.title === '模型与搜索'">
          <h3 class="mb-3 font-medium">回答篇幅</h3>
          <button
            v-for="option in RESPONSE_VERBOSITY_OPTIONS"
            :key="option.value"
            :aria-pressed="verbosity === option.value"
            class="w-full text-left"
            @click="verbosity = option.value"
          >
            <span
              >{{ option.label }}<small class="block">{{ option.description }}</small></span
            >
            <Check v-if="verbosity === option.value" class="ml-auto" :size="17" />
          </button>
        </template>
        <template v-else>
          <div v-for="item in demoHarnesses" :key="item.icon_key" class="flex gap-3 border-b py-4">
            <HarnessIcon :harness="item.icon_key" :size="20" />
            <div>
              {{ item.display_name }}
              <p>{{ item.connection }}</p>
              <p>{{ item.models.map((model) => model.label).join(' · ') }}</p>
            </div>
          </div>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
section * {
  border-color: var(--border-default);
}
button {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  white-space: nowrap;
  cursor: pointer;
  border-radius: var(--radius-md);
}
button:hover,
button[aria-current],
button[aria-pressed='true'] {
  background: var(--bg-subtle);
}
p,
small {
  font-size: 13px;
  margin-top: 4px;
  color: var(--text-muted);
  white-space: normal;
}
</style>
