<script setup lang="ts">
import { onMounted, ref, watch } from 'vue';
import {
  ArrowLeft,
  Check,
  ChevronRight,
  CircleUserRound,
  Cpu,
  Keyboard,
  PlugZap,
} from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
import type { ResponseVerbosity } from '@/types/api';
import { demoHarnesses, harnesses } from './harnesses';

const props = defineProps<{ mobile: boolean }>();
const emit = defineEmits<{ back: [] }>();
const verbosity = defineModel<ResponseVerbosity>('verbosity', { required: true });
const approvalMode = defineModel<'auto' | 'manual'>('approvalMode', { default: 'auto' });
const voiceEnabled = defineModel<boolean>('voiceEnabled', { default: true });

const pages = [
  { id: 'account', title: '我的账号', icon: CircleUserRound },
  { id: 'model', title: '模型与搜索', icon: Cpu },
  { id: 'input', title: '输入', icon: Keyboard },
  { id: 'harness', title: 'Harness 设置', icon: PlugZap },
] as const;

const page = ref<(typeof pages)[number]>(pages[0]);
const mobileMenu = ref(props.mobile);
watch(
  () => props.mobile,
  (isMobile) => {
    mobileMenu.value = isMobile;
  },
);

const back = ref<HTMLButtonElement>();
onMounted(() => back.value?.focus({ preventScroll: true }));

function openPage(item: (typeof pages)[number]) {
  page.value = item;
  mobileMenu.value = false;
}

const approvalOptions = [
  {
    value: 'auto' as const,
    label: '自动审批（默认）',
    description: 'Harness 请求读取文件、搜索或运行命令时自动通过，减少打断。',
  },
  {
    value: 'manual' as const,
    label: '手动审批',
    description: '每次权限请求均在对话中由你逐项确认，切换从下次发送生效。',
  },
];

function demoModelsFor(iconKey: string) {
  return demoHarnesses.find((item) => item.icon_key === iconKey)?.models;
}
</script>

<template>
  <section
    aria-label="设置"
    class="absolute inset-0 z-20 flex bg-[var(--bg-canvas)] text-sm"
    :class="{ 'flex-col': mobile }"
  >
    <div
      v-if="!mobile || mobileMenu"
      class="shrink-0 bg-[var(--bg-sidebar)] p-2"
      :class="mobile ? 'flex min-h-0 flex-1 flex-col' : 'w-[min(240px,30%)] border-r'"
    >
      <button ref="back" class="mb-2" @click="emit('back')">
        <ArrowLeft :size="18" />返回对话
      </button>
      <nav aria-label="设置分类" class="space-y-0.5 overflow-y-auto">
        <button
          v-for="item in pages"
          :key="item.id"
          :aria-current="!mobile && page.id === item.id ? 'page' : undefined"
          class="w-full"
          :class="{ 'min-h-11 text-base': mobile }"
          @click="openPage(item)"
        >
          <component :is="item.icon" :size="18" aria-hidden="true" />
          <span class="min-w-0 flex-1 text-left">{{ item.title }}</span>
          <ChevronRight v-if="mobile" :size="16" class="text-[var(--text-muted)]" aria-hidden="true" />
        </button>
      </nav>
    </div>

    <div v-if="!mobile || !mobileMenu" class="flex min-h-0 min-w-0 flex-1 flex-col">
      <header
        v-if="mobile"
        class="flex shrink-0 items-center justify-between border-b border-[var(--border-default)] px-2 py-1"
      >
        <button @click="mobileMenu = true">
          <ArrowLeft :size="18" />返回设置菜单
        </button>
        <button @click="emit('back')">返回对话</button>
      </header>
      <div class="min-w-0 flex-1 overflow-y-auto overscroll-contain">
        <div class="mx-auto max-w-2xl" :class="mobile ? 'p-5' : 'p-10'">
          <h2 class="mb-6 border-b pb-4 text-xl font-semibold">{{ page.title }}</h2>
          <div v-if="page.id === 'account'" class="flex items-center gap-4">
            <span
              class="grid size-12 place-items-center rounded-full bg-[var(--accent-primary)] text-lg text-[var(--accent-primary-foreground)]"
              >D</span
            >
            <div>
              demo@example.com
              <p>演示账号 · 正式工作区支持跨设备同步连接、偏好与对话</p>
            </div>
          </div>

          <template v-else-if="page.id === 'model'">
            <h3 class="mb-3 font-medium">回答篇幅</h3>
            <div class="space-y-1">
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
                <Check v-if="verbosity === option.value" class="ml-auto shrink-0" :size="17" />
              </button>
            </div>

            <h3 class="mt-6 mb-3 border-t pt-5 font-medium">工具权限</h3>
            <div class="space-y-1">
              <button
                v-for="option in approvalOptions"
                :key="option.value"
                :aria-pressed="approvalMode === option.value"
                class="w-full text-left"
                @click="approvalMode = option.value"
              >
                <span
                  >{{ option.label }}<small class="block">{{ option.description }}</small></span
                >
                <Check v-if="approvalMode === option.value" class="ml-auto shrink-0" :size="17" />
              </button>
            </div>
          </template>

          <template v-else-if="page.id === 'input'">
            <div class="flex items-center justify-between gap-4 rounded-xl border p-4">
              <div>
                <div class="font-medium">显示麦克风（本地语音输入）</div>
                <p>
                  服务电脑 CPU 本地转写，无需独显，支持按住说话与分段预览。关闭后将隐藏预览输入框的麦克风按钮。
                </p>
              </div>
              <button
                type="button"
                role="switch"
                :aria-checked="voiceEnabled"
                aria-label="显示麦克风"
                class="shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium"
                :class="
                  voiceEnabled
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
                    : 'text-[var(--text-secondary)]'
                "
                @click="voiceEnabled = !voiceEnabled"
              >
                {{ voiceEnabled ? '已开启' : '已关闭' }}
              </button>
            </div>
          </template>

          <template v-else>
            <div v-for="item in harnesses" :key="item.icon_key" class="flex gap-3 border-b py-4">
              <HarnessIcon :harness="item.icon_key" :size="20" class="mt-0.5 shrink-0" />
              <div>
                {{ item.display_name }}
                <p>{{ item.connection }}</p>
                <p v-if="demoModelsFor(item.icon_key)">
                  预览示例模型：{{
                    demoModelsFor(item.icon_key)!
                      .map((model) => model.label)
                      .join(' · ')
                  }}
                </p>
              </div>
            </div>
          </template>
        </div>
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
