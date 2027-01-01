<script setup lang="ts">
import RelayUpgradePrompt from '@/remote/RelayUpgradePrompt.vue';
import { useControls, useLayer } from '@/remote/controller';
import { computed, inject, onUnmounted, watchEffect } from 'vue';
import { PackageCheck } from 'lucide-vue-next';
import { updatesKey } from '@/composables/useClientUpdates';
import Button from '@/components/ui/Button.vue';
import ConfirmDialog from './ConfirmDialog.vue';
const machineLayer = useLayer();
const controls = useControls();
const upgrade = controls?.node?.upgrade;
const {
  notice,
  consent,
  target,
  pending,
  label,
  restart,
  primary,
  confirm,
  cancel,
  promptActive,
  upgradeActive,
  enabled,
  countdown,
  state,
} = inject(updatesKey)!;
const diagnosing = computed(
  () => !!upgrade?.request.value && enabled.value &&
    (!state.value || state.value.actions.includes('check')) && !consent.value,
);
const notes = computed(() => target.value?.upgrade_notes?.split('### ')[0].slice(0, 320).trim());
watchEffect(() => {
  upgradeActive.value = !!diagnosing.value;
  promptActive.value = upgradeActive.value || (controls?.localActive?.() ?? true);
});
onUnmounted(() => {
  upgradeActive.value = false;
  promptActive.value = false;
});
</script>
<template>
  <RelayUpgradePrompt v-if="upgrade && diagnosing" :upgrade="upgrade" />
  <Teleport :to="machineLayer">
    <aside
      v-if="notice && target && !consent && !diagnosing"
      role="status"
      class="fixed right-4 bottom-5 z-[120] max-h-[calc(100dvh-2.5rem)] overflow-y-auto max-w-[calc(100vw-2rem)] rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-4 text-sm text-[var(--text-primary)] shadow-lg"
    >
      <div class="flex items-center gap-2 font-medium">
        <PackageCheck class="text-[var(--accent-primary)]" :size="19" />Curio v{{ target.version }}
        已下载
      </div>
      <div v-if="countdown" class="mt-2 max-w-72 space-y-1">
        <p>
          <strong role="timer" class="tabular-nums text-[var(--accent-primary)]">{{
            countdown
          }}</strong>
          秒后自动安装并重启 Curio
        </p>
        <p class="text-xs text-[var(--text-secondary)]">其他设备会短暂断开。</p>
        <p
          v-if="notes"
          class="max-h-24 overflow-auto whitespace-pre-line break-words text-xs text-[var(--text-secondary)]"
        >
          {{ notes }}
        </p>
      </div>
      <p v-else-if="state?.auto_install" class="mt-2 text-xs text-[var(--text-secondary)]">
        工作区空闲后将开始 15 秒安装倒计时。
      </p>
      <div class="mt-3 flex flex-wrap items-center gap-2">
        <a
          :href="target.release_url"
          target="_blank"
          rel="noopener noreferrer"
          class="mr-2 text-xs text-[var(--text-secondary)] hover:underline"
          >查看更新内容</a
        >
        <Button size="sm" variant="ghost" @click="notice = false">稍后</Button>
        <Button v-if="countdown" variant="accent" size="sm" @click="confirm">立即安装</Button>
        <Button v-else variant="accent" size="sm" :disabled="!!pending" @click="primary">{{ label }}</Button>
      </div>
    </aside>
    <div
      v-if="restart"
      role="status"
      tabindex="-1"
      class="fixed inset-0 z-[180] grid place-items-center bg-black/30"
    >
      <p
        class="rounded-xl bg-[var(--bg-surface)] px-5 py-4 text-sm text-[var(--text-primary)] shadow-lg"
      >
        Curio 即将重启，连接恢复后将自动返回。
      </p>
    </div>
  </Teleport>
  <ConfirmDialog
    v-if="consent && target"
    :open="true"
    :title="'安装 Curio v' + target.version"
    description="更新会重启 Curio，其他设备会短暂断开。"
    :detail="notes"
    :danger="false"
    confirm-label="安装并重启"
    focus-cancel
    @update:open="!$event && cancel()"
    @confirm="confirm"
  />
</template>
