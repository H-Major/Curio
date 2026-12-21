<script setup lang="ts">
import { inject, onActivated, onMounted, ref, watch } from 'vue';
import { harnessSectionKey, type HarnessSectionName } from '@/composables/useConnectionSettings';

const props = defineProps<{ name: HarnessSectionName; waiting?: boolean }>();
const titles = { connection: '连接', providers: '服务商', models: '模型' };
const target = inject(harnessSectionKey, null);
const heading = ref<HTMLElement>();

// 快捷入口可能先于异步面板或连接卡片就绪。只有当前页能消费这次定位。
function reveal() {
  const el = heading.value;
  if (!target || target.value !== props.name || props.waiting || !el?.isConnected) return;
  target.value = undefined;
  el.focus({ preventScroll: true });
  el.scrollIntoView?.({ block: 'start' });
}

onMounted(reveal);
onActivated(reveal);
if (target) watch([target, () => props.waiting], reveal, { flush: 'post' });
</script>

<template>
  <section
    :data-section="name"
    :aria-labelledby="'harness-' + name"
    class="min-w-0 space-y-4"
    :class="name !== 'connection' && 'mt-8 border-t border-[var(--border-default)] pt-6'"
  >
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h3
        :id="'harness-' + name"
        ref="heading"
        tabindex="-1"
        class="text-lg font-semibold text-[var(--text-primary)]"
        :class="name === 'connection' ? 'scroll-mt-28' : 'scroll-mt-6'"
      >
        {{ titles[name] }}
      </h3>
      <slot name="actions" />
    </header>
    <slot />
  </section>
</template>
