<script setup lang="ts">
import { ref } from 'vue';
import Dialog from '@/components/ui/Dialog.vue';
import Button from '@/components/ui/Button.vue';
import { formatDateTime } from '@/lib/utils';
const props = defineProps<{ code: string; expires: string; email?: string; id: string }>();
const emit = defineEmits<{ close: [] }>();
const status = ref('');
async function copy() {
  try {
    await navigator.clipboard.writeText(props.code);
    status.value = '已复制，请妥善保管并及时清空剪贴板。';
  } catch {
    status.value = '复制失败，请手动选择并复制。';
  }
}
</script>
<template>
  <Dialog :open="true" :title="email ? '恢复码' : '邀请码'" @close="emit('close')">
    <div class="space-y-3 text-sm [overflow-wrap:anywhere]">
      <p v-if="email">
        持有此码和 {{ email }} 即可重设密码，请在站外核实身份后仅交给本人。15 分钟内一次有效。
      </p>
      <p v-else>24 小时内限一人注册，请私下交给受邀人。</p>
      <p>仅本次显示，关闭后无法找回。</p>
      <code class="block select-all rounded-md bg-[var(--bg-subtle)] p-3">{{ code }}</code>
      <p class="text-xs text-[var(--text-secondary)]">
        编号 {{ id }}<br />到期 {{ formatDateTime(expires) }}
      </p>
      <p role="status">{{ status }}</p>
    </div>
    <template #footer>
      <Button variant="outline" @click="emit('close')">关闭</Button>
      <Button @click="copy">复制</Button>
    </template>
  </Dialog>
</template>
