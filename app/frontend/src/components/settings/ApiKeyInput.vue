<script setup lang="ts">
import { ref } from 'vue';
import { Eye, EyeOff } from 'lucide-vue-next';
import Input from '@/components/ui/Input.vue';

defineProps<{ id: string; disabled?: boolean; readonly?: boolean; suffix?: string }>();
const key = defineModel<string>({ required: true });
const visible = ref(false);
</script>
<template>
  <div class="relative">
    <Input
      v-if="!readonly"
      :id="id"
      v-model="key"
      class="h-10 pr-11"
      :type="visible ? 'text' : 'password'"
      placeholder="请输入 API Key"
      autocomplete="off"
      autocapitalize="off"
      :spellcheck="false"
      :disabled="disabled"
    />
    <Input v-else :id="id" class="h-10" :model-value="'•••• ' + suffix" readonly />
    <button
      v-if="!readonly"
      type="button"
      class="absolute inset-y-0 right-0 grid w-10 place-items-center text-[var(--text-secondary)]"
      :aria-label="visible ? '隐藏 API Key' : '显示 API Key'"
      @click="visible = !visible"
    >
      <component :is="visible ? EyeOff : Eye" :size="16" />
    </button>
  </div>
</template>
