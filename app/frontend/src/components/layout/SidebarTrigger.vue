<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, inject } from 'vue';
import { Menu } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { sidebarPreviewKey } from '@/composables/useSidebarPreview';

const tr = useDisplayText();

const props = defineProps<{ mobile: boolean }>();
const preview = inject(sidebarPreviewKey, null);
const temporary = computed(() => !props.mobile && !!preview?.visible.value);
const label = computed(() => (props.mobile ? '打开侧栏' : '展开侧栏'));
</script>

<template>
  <!-- 由真实移动触发，路由或弹窗变化让按钮出现在静止指针下时不展开。 -->
  <Button
    variant="ghost"
    size="icon"
    class="size-9 text-[var(--text-primary)]"
    data-sidebar-trigger
    data-sidebar-region
    :tabindex="temporary ? -1 : undefined"
    :aria-expanded="temporary || !!preview?.drawerOpen()"
    :aria-label="tr(label)"
    :title="tr(label)"
    @pointermove="!mobile && preview?.hover($event)"
    @pointerleave="preview?.leaveTrigger()"
  >
    <Menu :size="20" :stroke-width="1.75" />
  </Button>
</template>
