<script setup lang="ts">
import { computed, ref } from 'vue';
import { Trash2 } from 'lucide-vue-next';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import Button from '@/components/ui/Button.vue';
import { useBranchStore } from '@/stores';
import { hasChildContent, type ChildSession } from '@/composables/useChildDrafts';
import type { BranchOrigin } from '@/types/api';
import SourceAnchorBar from './SourceAnchorBar.vue';
import ConversationWelcome from './ConversationWelcome.vue';
import Composer from './Composer.vue';

const props = defineProps<{ session: ChildSession; dual: boolean }>();
const emit = defineEmits<{
  'open-materials': [];
  'jump-parent': [source: BranchOrigin];
  'locate-parent': [source: BranchOrigin];
  discarded: [];
}>();
const store = useBranchStore();
const composer = ref<InstanceType<typeof Composer> | null>(null);
const confirming = ref(false);
const source = computed(() => ({
  parent_branch_id: props.session.parentBranchId,
  parent_branch_title: store.branchesById[props.session.parentBranchId]?.title ?? '',
  anchor: props.session.anchor,
}));
async function discard() {
  confirming.value = false;
  if ((await store.discardChild(props.session)) && !store.childSession) emit('discarded');
}
defineExpose({ focusComposer: () => composer.value?.focus() });
</script>
<template>
  <section
    data-testid="child-pane"
    aria-label="新建分支首问"
    class="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-canvas)]"
  >
    <SourceAnchorBar
      :source="source"
      title="新建分支"
      :prefix-badge="dual ? '当前层' : ''"
      prefix-badge-tone="accent"
      :show-locate-in-parent="dual"
      @jump-parent="emit('jump-parent', $event)"
      @locate-parent="emit('locate-parent', $event)"
    >
      <template #actions>
        <Button
          v-if="hasChildContent(session) || session.syncError"
          variant="ghost"
          size="iconSm"
          :disabled="session.status === 'preparing' || !!session.requestId || session.conflict"
          aria-label="丢弃草稿"
          title="丢弃草稿"
          data-testid="child-draft-discard"
          @click="confirming = true"
          ><Trash2 :size="17"
        /></Button>
      </template>
    </SourceAnchorBar>
    <div class="min-h-0 flex-1 overflow-y-auto" :class="dual ? 'px-3.5 py-4' : 'px-4 py-5 sm:px-6'">
      <ConversationWelcome class="mx-auto w-full max-w-[var(--reading-max-width)]" />
    </div>
    <Composer
      ref="composer"
      :child="session"
      :branch-id="session.parentBranchId"
      :compact="dual"
      @open-materials="emit('open-materials')"
      @activate-pane="store.setActiveComposerPane('current')"
    />
    <ConfirmDialog
      v-model:open="confirming"
      title="丢弃分支草稿？"
      description="将删除这份首问及其新增附件。来源对话和继承的资料会保留。"
      confirm-label="丢弃"
      @confirm="discard"
    />
  </section>
</template>
