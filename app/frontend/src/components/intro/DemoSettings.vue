<script setup lang="ts">
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { useDisplayText } from '@/lib/displayText';

import { onMounted, ref, watch } from 'vue';
import {
  ArrowLeft,
  Check,
  ChevronRight,
  KeyRound,
  Cpu,
  Keyboard,
  PlugZap,
} from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
import type { ResponseVerbosity } from '@/types/api';
import { demoHarnesses, harnesses } from './harnesses';

const tr = useDisplayText();

const props = defineProps<{ mobile: boolean }>();
const emit = defineEmits<{ back: [] }>();
const verbosity = defineModel<ResponseVerbosity>('verbosity', { required: true });
const approvalMode = defineModel<'auto' | 'manual'>('approvalMode', { default: 'auto' });
const voiceEnabled = defineModel<boolean>('voiceEnabled', { default: true });

const pages = [
  { id: 'account', title: '本地访问密码', icon: KeyRound },
  { id: 'model', title: '模型与搜索', icon: Cpu },
  { id: 'input', title: '输入与语音', icon: Keyboard },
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
    :aria-label="tr('设置')"
    class="absolute inset-0 z-20 flex bg-[var(--bg-canvas)] text-sm"
    :class="{ 'flex-col': mobile }"
  >
    <div
      v-if="!mobile || mobileMenu"
      class="shrink-0 bg-[var(--bg-sidebar)] p-2"
      :class="mobile ? 'flex min-h-0 flex-1 flex-col' : 'w-[min(240px,30%)] border-r'"
    >
      <button ref="back" class="mb-2" @click="emit('back')">
        <ArrowLeft :size="18" />{{ tr('返回对话') }}
      </button>
      <nav :aria-label="tr('设置分类')" class="space-y-0.5 overflow-y-auto">
        <button
          v-for="item in pages"
          :key="item.id"
          :aria-current="!mobile && page.id === item.id ? 'page' : undefined"
          class="w-full"
          :class="{ 'min-h-11 text-base': mobile }"
          @click="openPage(item)"
        >
          <component :is="item.icon" :size="18" aria-hidden="true" />
          <span class="min-w-0 flex-1 text-left">{{ tr(item.title) }}</span>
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
          <ArrowLeft :size="18" />{{ tr('返回设置菜单') }}
        </button>
        <button @click="emit('back')">{{ tr('返回对话') }}</button>
      </header>
      <div class="min-w-0 flex-1 overflow-y-auto overscroll-contain">
        <div class="mx-auto max-w-2xl" :class="mobile ? 'p-5' : 'p-10'">
          <h2 class="mb-6 border-b pb-4 text-xl font-semibold">{{ tr(page.title) }}</h2>
          <div v-if="page.id === 'account'" class="flex items-center gap-4">
            <KeyRound :size="24" aria-hidden="true" />
            <div>
              <h3>{{ tr('已设密码') }}</h3>
              <p>{{ tr('本机 HTTP 免登录。开启 HTTPS 后使用本地访问密码。') }}</p>
            </div>
          </div>

          <template v-else-if="page.id === 'model'">
            <h3 class="mb-3 font-medium">{{ tr('回答篇幅') }}</h3>
            <div class="space-y-1">
              <button
                v-for="option in RESPONSE_VERBOSITY_OPTIONS"
                :key="option.value"
                :aria-pressed="verbosity === option.value"
                class="w-full text-left"
                @click="verbosity = option.value"
              >
                <span
                  >{{ tr(option.label) }}<small class="block">{{ tr(option.description) }}</small></span
                >
                <Check v-if="verbosity === option.value" class="ml-auto shrink-0" :size="17" />
              </button>
            </div>

            <h3 class="mt-6 mb-3 border-t pt-5 font-medium">{{ tr('工具权限') }}</h3>
            <div class="space-y-1">
              <button
                v-for="option in approvalOptions"
                :key="option.value"
                :aria-pressed="approvalMode === option.value"
                class="w-full text-left"
                @click="approvalMode = option.value"
              >
                <span
                  >{{ tr(option.label) }}<small class="block">{{ tr(option.description) }}</small></span
                >
                <Check v-if="approvalMode === option.value" class="ml-auto shrink-0" :size="17" />
              </button>
            </div>
          </template>

          <template v-else-if="page.id === 'input'">
            <div class="flex items-center justify-between gap-4 rounded-xl border p-4">
              <div>
                <div class="font-medium">{{ tr('启用语音输入') }}</div>
                <p>
                  {{ tr('在电脑上用 CPU 本地转文字，支持按住说话与实时预览。关闭后会隐藏输入框里的麦克风按钮。') }}
                </p>
              </div>
              <button
                type="button"
                role="switch"
                :aria-checked="voiceEnabled"
                :aria-label="tr('启用语音输入')"
                class="shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium"
                :class="
                  voiceEnabled
                    ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
                    : 'text-[var(--text-secondary)]'
                "
                @click="voiceEnabled = !voiceEnabled"
              >
                {{ voiceEnabled ? tr('已开启') : tr('已关闭') }}
              </button>
            </div>
          </template>

          <template v-else>
            <div v-for="item in harnesses" :key="item.icon_key" class="flex gap-3 border-b py-4">
              <HarnessIcon :harness="item.icon_key" :size="20" class="mt-0.5 shrink-0" />
              <div>
                {{ item.display_name }}
                <p>{{ tr(item.connection) }}</p>
                <p v-if="demoModelsFor(item.icon_key)">
                  {{ tr('预览示例模型：') }}
                  <span
                    v-for="model in demoModelsFor(item.icon_key)"
                    :key="model.id"
                    class="mr-2 inline-flex items-center gap-1 align-middle"
                  >
                    <ModelIcon :model="model" />{{ model.label }}
                  </span>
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
