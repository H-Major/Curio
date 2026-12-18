<script setup lang="ts">
import { ref } from 'vue';
import { Trash2 } from 'lucide-vue-next';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import Button from '@/components/ui/Button.vue';
import { useBranchStore } from '@/stores';
import { hasChildContent, type ChildSession } from '@/composables/useChildDrafts';
import { useReadingGutter } from '@/composables/useReadingGutter';
import SourceQuote from './SourceQuote.vue';
import ConversationWelcome from './ConversationWelcome.vue';
import Composer from './Composer.vue';

const props = defineProps<{ session: ChildSession; dual: boolean }>();
const emit = defineEmits<{
  'open-materials': [];
  discarded: [];
}>();
const store = useBranchStore();
const composer = ref<InstanceType<typeof Composer> | null>(null);
const { scrollContainer, gutter } = useReadingGutter();
const confirming = ref(false);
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
    <div
      ref="scrollContainer"
      class="min-h-0 flex-1 overflow-y-auto"
      :class="dual ? 'px-3.5 py-4' : 'px-4 py-5 sm:px-6'"
      @click.capture="composer?.finishEditing()"
    >
      <div class="relative mx-auto w-full max-w-[var(--reading-max-width)]">
        <ConversationWelcome />
        <Button
          v-if="hasChildContent(session) || session.syncError"
          class="absolute top-2 right-2"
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
        <SourceQuote :anchor="session.anchor" class="mt-4" />
      </div>
    </div>
    <Composer
      ref="composer"
      :style="{ marginRight: gutter }"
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
