<script setup lang="ts">
import { ref } from 'vue';
import { Trash2 } from 'lucide-vue-next';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import Button from '@/components/ui/Button.vue';
import { useBranchStore } from '@/stores';
import { hasChildContent, type ChildSession } from '@/composables/useChildDrafts';
import FirstQuestionLayout from './FirstQuestionLayout.vue';
import Composer from './Composer.vue';

const props = defineProps<{ session: ChildSession; dual: boolean }>();
const emit = defineEmits<{
  'open-materials': [];
  discarded: [];
}>();
const store = useBranchStore();
const composer = ref<InstanceType<typeof Composer> | null>(null);
const confirming = ref(false);
async function discard() {
  confirming.value = false;
  if ((await store.discardChild(props.session)) && !store.childSession) emit('discarded');
}
defineExpose({ focusComposer: () => composer.value?.focus() });
</script>
<template>
  <section
    data-attachment-pane
    data-testid="child-pane"
    aria-label="新建分支"
    class="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-canvas)]"
  >
    <FirstQuestionLayout
      :compact="dual"
      :anchor="session.anchor"
      @finish-editing="composer?.finishEditing()"
    >
      <template #action>
        <Button
          v-if="hasChildContent(session) || session.syncError"
          variant="ghost"
          size="iconSm"
          :disabled="session.status === 'preparing' || !!session.requestId || session.conflict"
          aria-label="丢弃草稿"
          title="丢弃草稿"
          data-testid="child-draft-discard"
          @click="confirming = true"
        >
          <Trash2 :size="17" />
        </Button>
      </template>
      <Composer
        ref="composer"
        :child="session"
        :branch-id="session.parentBranchId"
        :compact="dual"
        @open-materials="emit('open-materials')"
        @activate-pane="store.setActiveComposerPane('current')"
      />
    </FirstQuestionLayout>
    <ConfirmDialog
      v-model:open="confirming"
      title="丢弃分支草稿？"
      description="将删除这段分支草稿和新添加的附件，原对话和上文带入的附件不受影响。"
      confirm-label="丢弃"
      @confirm="discard"
    />
  </section>
</template>
