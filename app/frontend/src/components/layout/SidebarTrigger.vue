<script setup lang="ts">
import { computed, inject } from 'vue';
import { Menu, PanelLeftOpen } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { sidebarPreviewKey } from '@/composables/useSidebarPreview';

const props = defineProps<{ mobile: boolean }>();
const preview = inject(sidebarPreviewKey, null);
const temporary = computed(() => !props.mobile && !!preview?.visible.value);
const label = computed(() => (props.mobile ? '打开导航菜单' : '展开侧栏'));
</script>

<template>
  <!-- 由真实移动触发，路由或弹窗变化让按钮出现在静止指针下时不展开。 -->
  <Button
    variant="ghost"
    size="icon"
    data-sidebar-trigger
    data-sidebar-region
    :tabindex="temporary ? -1 : undefined"
    :aria-expanded="mobile ? undefined : temporary"
    :aria-label="label"
    :title="label"
    @pointermove="!mobile && preview?.hover($event)"
    @pointerleave="preview?.leaveTrigger()"
  >
    <Menu v-if="mobile" :size="20" :stroke-width="1.75" />
    <PanelLeftOpen v-else :size="20" :stroke-width="1.75" />
  </Button>
</template>
