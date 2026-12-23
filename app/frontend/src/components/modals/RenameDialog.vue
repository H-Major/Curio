<script setup lang="ts">
import { ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';
import Input from '@/components/ui/Input.vue';

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    initialValue: string;
    placeholder?: string;
    submitLabel?: string;
    loading?: boolean;
  }>(),
  {
    placeholder: '请输入名称',
    submitLabel: '保存',
    loading: false,
  },
);

const emit = defineEmits<{
  'update:open': [value: boolean];
  submit: [value: string];
}>();

const value = ref(props.initialValue);

watch(
  () => [props.open, props.initialValue],
  ([isOpen]) => {
    if (isOpen) {
      value.value = props.initialValue;
    }
  },
);

function suggest(name: string) {
  if (!value.value.trim()) value.value = name;
}
defineExpose({ suggest });

function handleSubmit() {
  const trimmed = value.value.trim();
  if (!trimmed) return;
  emit('submit', trimmed);
}
</script>

<template>
  <Dialog
    :open="open"
    :title="title"
    :prevent-close="loading"
    max-width-class="max-w-sm"
    @update:open="emit('update:open', $event)"
  >
    <form class="space-y-3" @submit.prevent="handleSubmit">
      <Input
        v-model="value"
        :placeholder="placeholder"
        :disabled="loading"
        autofocus
      />
      <slot />
    </form>

    <template #footer>
      <Button
        variant="outline"
        size="sm"
        :disabled="loading"
        @click="emit('update:open', false)"
      >
        取消
      </Button>
      <Button
        size="sm"
        :disabled="loading || !value.trim()"
        @click="handleSubmit"
      >
        {{ loading ? '保存中…' : submitLabel }}
      </Button>
    </template>
  </Dialog>
</template>
