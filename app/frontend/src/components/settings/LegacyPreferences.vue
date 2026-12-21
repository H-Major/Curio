<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import { useDevicePreferences } from '@/lib/devicePreferences';
import Button from '@/components/ui/Button.vue';
import SettingRow from './SettingRow.vue';

const settings = useSettingsStore();
const device = useDevicePreferences();
const input = ref<HTMLInputElement>();
const message = ref('');
let version = 0;

async function load() {
  const file = input.value?.files?.[0];
  if (!file || !input.value || !device.admin || !device.live()) return;
  const request = ++version;
  input.value.value = '';
  try {
    if (file.size > 16384) throw new Error();
    const text = await file.text();
    if (request !== version || !device.live()) return;
    const count = device.importFile(text);
    settings.reloadPreferences();
    message.value = count ? '已导入外观设置，返回对话后即生效。' : '当前已有这些设置，未覆盖。';
  } catch {
    if (request === version && device.live())
      message.value = '导入失败，请确认选对了旧版导出的文件。';
  }
}
onBeforeUnmount(() => {
  version++;
});
</script>

<template>
  <SettingRow
    v-if="device.admin"
    label="导入旧版外观设置"
    description="导入旧版本导出的外观与布局 JSON 文件（不会覆盖你现在已改好的项）。"
  >
    <template #value
      ><p v-if="message" role="status" class="text-xs text-[var(--text-secondary)]">
        {{ message }}
      </p></template
    >
    <input ref="input" type="file" hidden accept="application/json,.json" @change="load" />
    <Button variant="ghost" size="sm" @click="input?.click()">选择文件</Button>
  </SettingRow>
</template>
