<script setup lang="ts">
import { shallowRef } from 'vue';
import { programClient } from '@/composables/usePrograms';
import type { Qualification } from '@/composables/useAcceptance';
import { useSettingsStore } from '@/stores/settings';
import Button from '@/components/ui/Button.vue';
import { useAccountActions } from './accountActions';
import AccountActions from './AccountActions.vue';
import BackgroundModelControls from '@/components/modals/BackgroundModelControls.vue';
import AcceptancePanel from './AcceptancePanel.vue';

// The settings category keys this component by Harness. Switching destroys
// the previous job poller, dialogs and pending reads together.
const props = defineProps<{ harnessId: string }>();
const settings = useSettingsStore();
const client = programClient(props.harnessId);
const qualification = shallowRef<Qualification>();
const panel = shallowRef<InstanceType<typeof AcceptancePanel>>();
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
    <template #header>
      <div role="group" aria-label="选择验收程序" class="flex flex-wrap items-center gap-2">
        <slot />
        <Button
          v-if="panel && !panel.running"
          size="sm"
          :disabled="!panel.canStart"
          @click="panel.startAll()"
          >一键验收全部</Button
        >
      </div>
    </template>
    <AcceptancePanel
      v-if="qualification"
      ref="panel"
      :harness-id="harnessId"
      :qualification="qualification"
      @changed="changed"
    />
    <p v-else class="meta">当前服务暂不提供版本验收。</p>
    <details class="rounded-xl border border-[var(--border-default)] p-3 text-sm">
      <summary class="cursor-pointer">
        辅助配置模型 · {{ settings.globalSettings.configuration_model ? '已设置' : '可选' }}
      </summary>
      <BackgroundModelControls class="mt-3" purpose="configuration">
        所有 Harness
        共用。点击“判断版本区间”时，用你的连接判断版本先后，支持联网的模型可以查询官方发布记录。每次判断可能消耗模型额度。
      </BackgroundModelControls>
    </details>
  </AccountActions>
</template>
