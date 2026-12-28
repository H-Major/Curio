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
  'demo.open': '开启体验模式',
  'demo.close': '关闭体验模式',
  'demo.copy': '读取体验链接',
  'demo.rotate': '重新生成体验链接',
  'demo.enter': '进入体验工作区',
  'demo.prepare': '校验体验链接',
  'demo.group.enable': '开放体验 Harness',
  'demo.group.disable': '关闭体验 Harness',
  'demo.select': '开放体验模型',
  'demo.unselect': '撤销体验模型',
  setup: '注册管理员账号',
  'local.init': '初始化本机工作区',
  'local.session': '本机免登录',
  login: '登录',
  logout: '退出',
  register: '注册',
  reauth: '验证当前密码',
  password: '修改密码',
  refresh: '刷新登录状态',
  'logout.all': '退出全部设备',
  'device.revoke': '下线设备',
  'policy.open': '开放普通用户访问',
  'policy.close': '关闭普通用户访问',
  'invitation.issued': '生成邀请码',
  'invitation.revoked': '作废邀请码',
  'recovery.issued': '生成密码重置码',
  'recovery.revoked': '作废密码重置码',
  'recovery.replaced': '重新生成密码重置码',
  'recovery.used': '通过重置码修改密码',
  'user.disable': '禁用用户',
  'user.enable': '启用用户',
  'user.delete': '删除用户',
  'user.undo-delete': '撤销删除用户',
  'network.open': '开放公网访问',
  'network.close': '关闭公网访问',
  'domains.prepare': '开始修改公网域名',
  'domains.update': '更新公网域名',
  'tunnel.port.update': '更新隧道端口',
  'endpoint.approve': '允许自定义服务地址',
  'endpoint.revoke': '取消允许自定义服务地址',
  'sandbox.auto': '开启沙箱',
  'sandbox.off': '关闭沙箱',
  'harness.enable': '启用 Harness',
  'harness.disable': '停用 Harness',
};
</script>
<template>
  <AccountActions :actions="actions">
    <template #intro>记录最近的登录、账号与安全设置变更（按最新在前排序）。为保护隐私，只显示账号编号，不显示对话内容。</template>
    <p v-if="!page.items.length" class="meta">暂无记录</p>
    <ul>
      <li v-for="item in page.items" :key="item.id" class="record">
        <div>
          <p class="font-medium">
            {{ labels[item.event] ?? item.event }} ·
            {{ item.result === 'ok' ? '成功' : item.result === 'denied' ? '已拒绝' : item.result === 'failed' ? '失败' : item.result }}
          </p>
          <p class="meta">{{ formatDateTime(item.created_at) }}</p>
          <p class="meta">
            操作账号：{{ item.actor_id ?? '—' }}<br />操作对象：{{ item.target_id ?? '—' }}<br />记录编号：{{ item.request_id }}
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
