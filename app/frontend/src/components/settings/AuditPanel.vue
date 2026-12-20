<script setup lang="ts">
import { useAuthStore } from '@/stores/auth';
import type { AuditRecord } from '@/types/auth';
import Button from '@/components/ui/Button.vue';
import { formatDateTime } from '@/lib/utils';
import AccountActions from './AccountActions.vue';
import { useAccountActions, useRecords } from './accountActions';
const admin = useAuthStore().client.admin;
const { page, first, more } = useRecords<AuditRecord>((opts) => admin.audit(opts));
const actions = useAccountActions(first);
const labels: Record<string, string> = {
  setup: '初始化管理员',
  login: '登录',
  logout: '退出',
  register: '注册',
  reauth: '验证当前密码',
  password: '修改密码',
  refresh: '续期',
  'logout.all': '退出全部设备',
  'device.revoke': '撤销设备',
  'policy.open': '开放普通访问',
  'policy.close': '关闭普通访问',
  'invitation.issued': '生成邀请码',
  'invitation.revoked': '作废邀请码',
  'recovery.issued': '生成恢复码',
  'recovery.revoked': '作废恢复码',
  'recovery.replaced': '替换恢复码',
  'recovery.used': '重设密码',
  'user.disable': '禁用用户',
  'user.enable': '启用用户',
  'user.delete': '删除用户',
  'user.undo-delete': '撤销删除',
  'network.open': '开放公网',
  'network.close': '关闭公网',
  'domains.prepare': '准备修改域名',
  'domains.update': '更新域名',
  'endpoint.approve': '批准端点',
  'endpoint.revoke': '撤销端点',
  'sandbox.auto': '启用沙箱',
  'sandbox.off': '关闭沙箱',
  'harness.enable': '全局启用 Harness',
  'harness.disable': '全局禁用 Harness',
};
</script>
<template>
  <AccountActions :actions="actions">
    <template #intro>按时间倒序显示安全事件。操作人与目标仅显示标识。</template>
    <p v-if="!page.items.length" class="meta">暂无记录</p>
    <ul>
      <li v-for="item in page.items" :key="item.id" class="record">
        <div>
          <p class="font-medium">
            {{ labels[item.event] ?? item.event }} ·
            {{ item.result === 'ok' ? '成功' : item.result }}
          </p>
          <p class="meta">{{ formatDateTime(item.created_at) }}</p>
          <p class="meta">
            操作人 {{ item.actor_id ?? '—' }}<br />目标 {{ item.target_id ?? '—' }}<br />请求
            {{ item.request_id }}
          </p>
        </div>
      </li>
    </ul>
    <Button
      v-if="page.next_cursor"
      :disabled="actions.busy"
      variant="outline"
      @click="actions.reload(more)"
      >更多记录</Button
    >
  </AccountActions>
</template>
