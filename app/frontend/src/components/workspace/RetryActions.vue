<script setup lang="ts">
import { Pencil, RotateCcw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';

defineProps<{ canEdit: boolean; disabled: boolean; retrying: boolean }>();
defineEmits<{ edit: []; retry: [] }>();
</script>

<template>
  <div class="flex flex-wrap justify-end gap-1.5">
    <Button v-if="canEdit" variant="outline" size="xs" :disabled="disabled" @click="$emit('edit')">
      <Pencil :size="13" :stroke-width="1.75" />
      重新编辑
    </Button>
    <Button
      variant="outline"
      size="xs"
      :disabled="disabled"
      :aria-busy="retrying"
      @click="$emit('retry')"
    >
      <RotateCcw
        :size="13"
        :stroke-width="1.75"
        :class="{ 'motion-safe:animate-spin': retrying }"
      />
      重新发送
    </Button>
  </div>
</template>
