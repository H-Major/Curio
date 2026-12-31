<script setup lang="ts">
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { computed } from 'vue';
import { KeyRound, LockKeyhole, LogOut } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { modelName } from '@/composables/useModelChoices';
import { existingProgramLabel, programActions } from '@/lib/versions';
import SettingRow from './SettingRow.vue';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';

const props = defineProps<{ tab: string; harness?: string }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const program = computed(() => settings.registered.get(props.harness ?? ''));
const modelGroups = computed(() => {
  const groups = new Map<string, { id: string; name: string; native_id?: string | null }[]>();
  for (const model of program.value?.models ?? []) {
    const name = model.connection_label || program.value!.display_name;
    const items = groups.get(name) ?? [];
    items.push({ id: model.id, name: modelName(model), native_id: model.native_id });
    groups.set(name, items);
  }
  return groups;
});
const rows: Record<
  string,
  { label: string; detail: string; actions?: string[]; enabled?: boolean }[]
> = {
  demo: [
    {
      label: '体验模式',
      detail: '由分享者选择可以体验的 Harness 和模型。',
      enabled: true,
      actions: ['复制体验链接', '重新生成链接'],
    },
  ],
  public: [
    {
      label: '远程访问',
      detail: '通过已登记的 HTTPS 域名在手机或其他电脑打开 Curio。',
      enabled: true,
      actions: ['添加域名', '保存'],
    },
  ],
  data: [
    {
      label: '我的数据备份',
      detail: '管理项目、对话、草稿和附件的备份。',
      actions: ['立即备份', '恢复备份'],
    },
  ],
  acceptance: [
    {
      label: 'Harness 版本验收',
      detail: '检查版本兼容性并在本实例发布。',
      actions: ['一键验收全部', '发布到实例'],
    },
  ],
  audit: [
    {
      label: '登录与操作记录',
      detail: '记录登录与关键设置变更，体验模式下不会显示。',
      actions: ['刷新'],
    },
  ],
};
</script>
<template>
  <section class="space-y-3 text-sm">
    <p class="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
      <LockKeyhole :size="14" />{{
        tab === 'acceptance' ? '体验模式下，管理功能仅供查看。' : '当前为体验模式，这里仅可查看，无法修改设置。'
      }}
    </p>
    <template v-if="tab === 'account'">
      <SettingRow label="体验用户">
        <Button size="sm" variant="outline" :disabled="auth.logoutPending" @click="auth.logout()"
          ><LogOut :size="15" />退出 Curio</Button
        >
      </SettingRow>
      <SettingRow label="本地访问密码" description="管理 HTTPS 登录和设备。">
        <div class="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" disabled><KeyRound :size="15" />修改密码</Button>
          <Button size="sm" variant="outline" disabled>退出全部设备</Button>
        </div>
      </SettingRow>
    </template>
    <template v-else-if="program">
      <SettingRow label="启用" description="由分享者管理此 Harness。"
        ><Switch disabled :model-value="program.personal_enabled" aria-label="启用"
      /></SettingRow>
      <div class="flex flex-wrap gap-2">
        <Button
          v-for="label in [
            existingProgramLabel,
            programActions.install,
            '检查更新',
            programActions['versions/update'],
            programActions['versions/rollback'],
            programActions.uninstall,
          ]"
          :key="label"
          size="sm"
          variant="outline"
          disabled
          >{{ label }}</Button
        >
      </div>
      <SettingRow label="连接" description="体验账号使用分享者开放的连接。">
        <div class="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" disabled>添加连接</Button
          ><Button size="sm" variant="outline" disabled>检查连接</Button
          ><Button size="sm" variant="outline" disabled>断开连接</Button>
        </div>
      </SettingRow>
      <h3 class="font-medium">可体验的模型</h3>
      <p v-if="!program.models.length" class="text-[var(--text-secondary)]">暂无可用模型</p>
      <div v-for="[provider, models] in modelGroups" :key="provider" role="group" :aria-label="provider">
        <h4 class="text-xs text-[var(--text-secondary)]">{{ provider }}</h4>
        <label v-for="model in models" :key="model.id" class="flex items-center gap-2 break-all">
          <input disabled checked type="checkbox" />
          <ModelIcon :model="{ native_id: model.native_id, label: model.name }" />{{ model.name }}
        </label>
      </div>
    </template>
    <SettingRow
      v-for="row in rows[tab]"
      :key="row.label"
      :label="row.label"
      :description="row.detail"
    >
      <div class="flex flex-wrap items-center gap-2">
        <Button v-for="action in row.actions" :key="action" size="sm" variant="outline" disabled>{{
          action
        }}</Button>
        <Switch
          v-if="row.enabled !== undefined"
          disabled
          :model-value="row.enabled"
          :aria-label="row.label"
        />
      </div>
    </SettingRow>
  </section>
</template>
