<script setup lang="ts">
import { shallowRef, watch } from 'vue';
import { programClient } from '@/composables/usePrograms';
import type { Qualification } from '@/composables/useAcceptance';
import type { AcceptanceQueueState } from '@/composables/useAcceptanceQueue';
import { useAccountActions } from './accountActions';
import AccountActions from './AccountActions.vue';
import AcceptancePanel from './AcceptancePanel.vue';

const props = defineProps<{ harnessId: string; queue: AcceptanceQueueState }>();
const emit = defineEmits<{ changed: [] }>();
const client = programClient(props.harnessId);
const qualification = shallowRef<Qualification>();
const actions = useAccountActions(async () => {
  const request = client.versions();
  props.queue.restore(props.harnessId, request);
  qualification.value = (await request).qualification;
});
// A batch can advance while this program is open. Refresh just this
// program's version ranges when its own item leaves the queue.
watch(
  () => props.queue.inQueue(props.harnessId),
  (active, previous) => {
    if (previous && !active) void actions.reload();
  },
);
function changed() {
  void actions.reload();
  emit('changed');
}
</script>

<template>
  <AccountActions :actions="actions" compact>
    <AcceptancePanel
      v-if="qualification"
      :harness-id="harnessId"
      :qualification="qualification"
      :queue="queue"
      @changed="changed"
    />
    <p v-else class="meta">当前服务暂不提供版本验收。</p>
  </AccountActions>
</template>
