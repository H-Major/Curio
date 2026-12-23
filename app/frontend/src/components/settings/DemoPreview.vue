<script setup lang="ts">
import { computed } from 'vue';
import { KeyRound, LockKeyhole, LogOut } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import SettingRow from './SettingRow.vue';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';

const props = defineProps<{ tab: string; harness?: string }>();
const auth = useAuthStore();
const settings = useSettingsStore();
const program = computed(() => settings.registered.get(props.harness ?? ''));
const rows: Record<
  string,
  { label: string; detail: string; actions?: string[]; enabled?: boolean }[]
> = {
  users: [
    {
      label: '开放普通用户注册、登录',
      detail: '通过邀请码加入站点，使用各自的工作区。',
      enabled: auth.view?.user_access_enabled ?? false,
    },
    {
      label: '体验模式',
      detail: '由分享者选择可以体验的 Harness 和模型。',
      enabled: true,
      actions: ['复制体验链接', '重新生成链接'],
    },
    { label: '邀请码', detail: '生成或作废一次性邀请码。', actions: ['生成邀请码'] },
    {
      label: '用户列表',
      detail: '管理账号状态和密码重置码。体验时不显示真实用户。',
      actions: ['禁用', '重置密码', '删除'],
    },
  ],
  security: [
    {
      label: '沙箱',
      detail: '自动保护 AI 程序运行环境。',
      enabled: true,
      actions: ['重新检测', '安装组件'],
    },
  ],
  public: [
    {
      label: '公网访问',
      detail: '通过已登记的 HTTPS 域名访问 Curio。',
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
      label: '安全日志',
      detail: '记录登录、权限及配置变更。体验时不显示站点日志。',
      actions: ['刷新'],
    },
  ],
};
</script>
<template>
  <section class="space-y-3 text-sm">
    <p class="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
      <LockKeyhole :size="14" />体验模式下，管理功能仅供查看。
    </p>
    <template v-if="tab === 'account'">
      <SettingRow
        label="体验管理员 · 内容共享"
        description="所有体验者都能编辑已保存的草稿、发送待发附件，以及修改或删除历史内容。请勿提交敏感信息。"
      >
        <Button size="sm" variant="outline" :disabled="auth.logoutPending" @click="auth.logout()"
          ><LogOut :size="15" />退出 Curio</Button
        >
      </SettingRow>
      <SettingRow label="账号安全" description="管理登录密码和设备。">
        <div class="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" disabled><KeyRound :size="15" />修改密码</Button>
          <Button size="sm" variant="outline" disabled>退出全部设备</Button>
        </div>
      </SettingRow>
    </template>
    <template v-else-if="program">
      <SettingRow label="全局启用" description="管理服务电脑上的程序及可用范围。"
        ><Switch disabled :model-value="program.global_enabled" aria-label="全局启用"
      /></SettingRow>
      <div class="flex flex-wrap gap-2">
        <Button
          v-for="label in [
            '使用已有程序',
            '一键安装',
            '检查更新',
            '更新版本',
            '回退版本',
            '卸载程序',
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
      <label
        v-for="model in program.models"
        :key="model.id"
        class="flex items-center gap-2 break-all"
        ><input disabled checked type="checkbox" />{{ model.label }}
        <span class="text-xs text-[var(--text-secondary)]">{{
          model.connection_label
        }}</span></label
      >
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
