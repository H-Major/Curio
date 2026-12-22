<script setup lang="ts">
import { shallowRef } from 'vue';
import { programClient } from '@/composables/usePrograms';
import type { Qualification } from '@/composables/useAcceptance';
import { useSettingsStore } from '@/stores/settings';
import { useAccountActions } from './accountActions';
import AccountActions from './AccountActions.vue';
import AcceptancePanel from './AcceptancePanel.vue';

// The settings category keys this component by Harness. Switching destroys
// the previous job poller, dialogs and pending reads together.
const props = defineProps<{ harnessId: string }>();
const settings = useSettingsStore();
const client = programClient(props.harnessId);
const qualification = shallowRef<Qualification>();
const actions = useAccountActions(async () => {
  qualification.value = (await client.versions()).qualification;
});
function changed() {
  void actions.reload();
  void settings.refreshCapabilities().catch(() => {});
}
</script>

<template>
  <AccountActions :actions="actions" compact>
    <AcceptancePanel
      v-if="qualification"
      :harness-id="harnessId"
      :qualification="qualification"
      @changed="changed"
    />
    <p v-else class="meta">当前服务暂不提供版本验收。</p>
  </AccountActions>
</template>
