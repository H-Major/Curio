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
    message.value = count ? '已导入偏好。重新打开工作区后应用布局。' : '已有对应偏好，未覆盖。';
  } catch {
    if (request === version && device.live())
      message.value = '未能完成导入，请检查文件格式与浏览器存储权限。';
  }
}
onBeforeUnmount(() => {
  version++;
});
</script>

<template>
  <SettingRow
    v-if="device.admin"
    label="导入旧版设备偏好"
    description="从旧版本机导出的 JSON 载入外观、输入及布局。文件只在本页读取，保留已有偏好。"
  >
    <template #value
      ><p v-if="message" role="status" class="text-xs text-[var(--text-secondary)]">
        {{ message }}
      </p></template
    >
    <input ref="input" type="file" hidden accept="application/json,.json" @change="load" />
    <Button variant="ghost" size="sm" @click="input?.click()">选择偏好文件</Button>
  </SettingRow>
</template>
