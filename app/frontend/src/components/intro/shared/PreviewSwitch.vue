<script setup lang="ts">
import { Monitor, Smartphone } from 'lucide-vue-next';
import { useDisplayText } from '@/lib/displayText';

const tr = useDisplayText();
const mobile = defineModel<boolean>({ required: true });
</script>

<template>
  <div class="device-switch" role="group" :aria-label="tr('预览设备')">
    <button type="button" :aria-pressed="!mobile" @click="mobile = false">
      <Monitor :size="16" />{{ tr('桌面端') }}
    </button>
    <button type="button" :aria-pressed="mobile" @click="mobile = true">
      <Smartphone :size="16" />{{ tr('移动端') }}
    </button>
  </div>
</template>

<style scoped>
.device-switch {
  display: flex;
  width: fit-content;
  margin-inline: auto;
  gap: 2px;
  background: var(--brand-device-switch);
  border: 1px solid var(--brand-device-border);
  border-radius: 999px;
  padding: 4px;
}
.device-switch button {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 7px;
  min-height: 36px;
  min-width: 104px;
  border-radius: inherit;
  cursor: pointer;
  color: var(--brand-device-label);
  font-size: 14px;
  transition:
    background-color 180ms,
    color 180ms;
}
.device-switch button:hover {
  color: white;
}
.device-switch button[aria-pressed='true'] {
  color: white;
  background: var(--brand-device-selected);
}
</style>
