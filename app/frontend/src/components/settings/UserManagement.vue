<script setup lang="ts">
import { onScopeDispose, ref } from 'vue';
import DemoSettings from './DemoSettings.vue';
import Button from '@/components/ui/Button.vue';
import Switch from '@/components/ui/Switch.vue';
import SettingRow from './SettingRow.vue';
import CodeReveal from './CodeReveal.vue';
import AccountActions from './AccountActions.vue';
import { vFocusPolicy, useAccountActions, useRecords } from './accountActions';
import { formatDateTime } from '@/lib/utils';
import { useAuthStore } from '@/stores/auth';
import type { Invitation, UserRecord, UserAction, Policy, DemoPolicy } from '@/types/auth';

defineProps<{ focusPolicy?: boolean }>();
defineEmits<{ security: []; network: [] }>();
const auth = useAuthStore();
const admin = auth.client.admin;
const policy = ref<Policy>();
const users = useRecords<UserRecord>((opts) => admin.users(opts));
const invitations = useRecords<Invitation>((opts) => admin.invitations(opts));
const issued = ref<{ code: string; id: string; expires: string; email?: string }>();
let disposed = false;
const actions = useAccountActions(async () => {
  [policy.value] = await Promise.all([admin.policy(), users.first(), invitations.first()]);
});
const now = ref(Date.now());
const clock = setInterval(() => {
  now.value = Date.now();
  if (issued.value && Date.parse(issued.value.expires) <= now.value) issued.value = undefined;
}, 1000);
onScopeDispose(() => {
  disposed = true;
  clearInterval(clock);
  issued.value = undefined;
});

const states = {
  active: '正常',
  disabled: '已禁用',
  pending_delete: '等待删除',
  purging: '正在删除数据',
  provisioning: '正在创建账号',
};
const codes = { unused: '未使用', used: '已使用', revoked: '已作废', expired: '已过期' };
function status(item: Invitation) {
  return item.state === 'unused' && Date.parse(item.expires_at) <= now.value
    ? 'expired'
    : item.state;
}
function syncDemo(next: DemoPolicy, saved: boolean) {
  const current = policy.value;
  if (!current || next.revision <= current.revision) return;
  if (!saved || next.revision !== current.revision + 1) {
    void actions.reload();
    return;
  }
  current.revision = next.revision;
  current.demo_enabled = next.enabled;
  if (next.enabled) current.ever_multi_user = true;
}
function changeAccess(enabled: boolean) {
  const current = policy.value;
  if (!current || (enabled && current.sandbox_mode !== 'auto')) return;
  void actions.ask({
    title: enabled ? '开放普通用户访问' : '关闭普通用户访问',
    target: '普通用户注册、登录',
    description: enabled
      ? current.ever_multi_user
        ? '已启用的普通账号可以重新登录，之前下线的设备需要重新登录。'
        : '首次开放后，AI 程序将始终在沙箱内运行（之后即使关闭普通用户访问，也不会改回无沙箱运行）。开启后，已启用账号可登录，拿到邀请码的人可注册。'
      : '所有普通用户会立即下线，正在生成的回答会停止，未使用的邀请码和密码重置码也会失效。账号和对话数据会保留，管理员不受影响。',
    submit: () => admin.updatePolicy(current.revision, { user_access_enabled: enabled }),
  });
}
function invite() {
  void actions.ask({
    title: '生成邀请码',
    issuesCode: true,
    target: '一名新用户',
    description: '拿到邀请码的人可以在 24 小时内注册一个普通账号，请私下发给受邀人。',
    danger: false,
    async submit() {
      const item = await admin.invite();
      if (disposed) return;
      issued.value = { code: item.code, id: item.id, expires: item.expires_at };
    },
  });
}
function revoke(item: Invitation) {
  void actions.ask({
    title: '作废邀请码',
    target: item.id,
    description: '作废后，这个邀请码就不能再用来注册了。',
    submit: () => admin.revokeInvitation(item.id),
  });
}
function recovery(user: UserRecord) {
  void actions.ask({
    title: user.recovery ? '重新生成密码重置码' : '生成密码重置码',
    issuesCode: true,
    target: user.email,
    description:
      (user.recovery ? '原来的重置码会立即失效。' : '') +
      '凭此重置码和邮箱就能重设密码，请确认对方身份后再私下发给本人。',
    async submit() {
      const item = await admin.issueRecovery(user.id, user.revision);
      if (disposed) return;
      issued.value = { code: item.code, id: item.id, expires: item.expires_at, email: user.email };
    },
  });
}
function revokeRecovery(user: UserRecord) {
  const id = user.recovery?.id;
  if (!id) return;
  void actions.ask({
    title: '作废密码重置码',
    target: user.email,
    description: '作废后，对方就不能再用这个码重设密码了。',
    submit: () => admin.revokeRecovery(user.id, user.revision, id),
  });
}
function update(user: UserRecord, action: UserAction | 'delete') {
  const titles = {
    disable: '禁用用户',
    enable: '启用用户',
    delete: '删除用户',
    'undo-delete': '撤销删除',
  };
  const descriptions = {
    disable: '对方会立即下线，正在生成的回答会停止，未使用的重置码也会失效。对话和数据会保留。',
    enable: '对方在开放普通用户访问时可以重新登录。',
    'undo-delete': '保留该账号的全部数据，状态恢复为「已禁用」，需要再点「启用用户」才能登录。',
    delete:
      '对方会立即下线并冻结账号。7 天后将永久删除该用户的全部对话、附件、账号密钥和备份。预计在 ' +
      formatDateTime(new Date(Date.now() + 7 * 86400000).toISOString()) +
      ' 前都可撤销，具体以提交后显示的时间为准。',
  };
  void actions.ask({
    title: titles[action],
    target: user.email,
    description: descriptions[action],
    danger: action === 'delete' || action === 'disable',
    submit: () =>
      action === 'delete'
        ? admin.deleteUser(user.id, user.revision)
        : admin.changeUser(user.id, user.revision, action),
  });
}
</script>

<template>
  <AccountActions :actions="actions">
    <template #intro>管理谁可以注册登录，以及各个账号的状态。管理员看不到别人的项目、对话或密钥。</template>
    <div v-if="policy" id="access-policy" v-focus-policy="focusPolicy" tabindex="-1">
      <SettingRow
        label="开放普通用户注册、登录"
        :description="
          policy.user_access_enabled ? '已开放 · 可用邀请码注册' : '已关闭 · 普通账号无法注册和登录'
        "
      >
        <Switch
          :model-value="policy.user_access_enabled"
          :disabled="actions.busy || policy.sandbox_mode !== 'auto'"
          aria-label="开放普通用户注册、登录"
          @update:model-value="changeAccess"
        />
      </SettingRow>
      <div
        v-if="policy.sandbox_mode !== 'auto'"
        class="flex flex-wrap items-center gap-2 rounded-md bg-[var(--bg-subtle)] p-3"
      >
        为了保护多人使用时的数据隔离，请先在「安全」中开启沙箱
        <Button variant="outline" size="sm" :disabled="actions.busy" @click="$emit('security')"
          >前往安全设置</Button
        >
      </div>
    </div>
    <DemoSettings
      v-if="policy && auth.view?.state === 'authenticated' && auth.view.permissions.includes('demo.manage')"
      :revision="policy.revision"
      @changed="syncDemo"
      @security="$emit('security')"
      @network="$emit('network')"
    />
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h3 class="font-semibold">邀请码</h3>
      <Button v-if="policy?.user_access_enabled" :disabled="actions.busy" @click="invite"
        >生成邀请码</Button
      >
    </div>
    <p v-if="!invitations.page.value.items.length" class="meta">暂无邀请码</p>
    <ul>
      <li v-for="item in invitations.page.value.items" :key="item.id" class="record">
        <div>
          {{ codes[status(item)] }} · 编号 {{ item.id }}
          <p class="meta">
            生成 {{ formatDateTime(item.created_at) }} · 到期 {{ formatDateTime(item.expires_at) }}
          </p>
          <p v-if="item.used_at" class="meta">使用 {{ formatDateTime(item.used_at) }}</p>
          <p v-if="item.revoked_at" class="meta">作废 {{ formatDateTime(item.revoked_at) }}</p>
        </div>
        <Button
          v-if="status(item) === 'unused'"
          size="sm"
          variant="outline"
          :disabled="actions.busy"
          @click="revoke(item)"
          >作废邀请码</Button
        >
      </li>
    </ul>
    <Button
      v-if="invitations.page.value.next_cursor"
      variant="ghost"
      :disabled="actions.busy"
      @click="actions.reload(invitations.more)"
      >更多邀请码</Button
    >
    <h3 class="font-semibold">用户列表</h3>
    <ul>
      <li v-for="user in users.page.value.items" :key="user.id" class="record">
        <div>
          <p class="font-medium">{{ user.email }}</p>
          <p class="meta">
            {{ user.role === 'admin' ? '管理员' : '普通用户' }} · {{ states[user.state] }}<br />创建
            {{ formatDateTime(user.created_at) }}<br />编号 {{ user.id }}
          </p>
          <p v-if="user.delete_after" class="mt-1 text-xs text-[var(--status-danger)]">
            {{ formatDateTime(user.delete_after) }} 前可撤销，过期后永久删除
          </p>
          <p v-if="user.recovery" class="meta">
            密码重置码有效期至 {{ formatDateTime(user.recovery.expires_at) }}
          </p>
        </div>
        <template v-if="user.role === 'user'">
          <div v-if="user.state === 'active' || user.state === 'disabled'" class="space-y-2">
            <div class="controls">
              <Button
                v-if="user.state === 'disabled'"
                size="sm"
                variant="outline"
                :disabled="actions.busy"
                @click="update(user, 'enable')"
                >启用用户</Button
              >
              <template v-else>
                <Button
                  size="sm"
                  variant="outline"
                  :disabled="actions.busy"
                  @click="update(user, 'disable')"
                  >禁用用户</Button
                >
                <Button
                  v-if="policy?.user_access_enabled"
                  size="sm"
                  variant="outline"
                  :disabled="actions.busy"
                  @click="recovery(user)"
                  >{{ user.recovery ? '重新生成密码重置码' : '生成密码重置码' }}</Button
                >
                <Button
                  v-if="user.recovery && Date.parse(user.recovery.expires_at) > now"
                  size="sm"
                  variant="outline"
                  :disabled="actions.busy"
                  @click="revokeRecovery(user)"
                  >作废密码重置码</Button
                >
              </template>
            </div>
            <Button
              size="sm"
              variant="destructiveOutline"
              :disabled="actions.busy"
              @click="update(user, 'delete')"
              >删除用户</Button
            >
          </div>
          <Button
            v-if="
              user.state === 'pending_delete' &&
              user.delete_after &&
              Date.parse(user.delete_after) > now
            "
            variant="outline"
            :disabled="actions.busy"
            @click="update(user, 'undo-delete')"
            >撤销删除</Button
          >
        </template>
      </li>
    </ul>
    <Button
      v-if="users.page.value.next_cursor"
      variant="ghost"
      :disabled="actions.busy"
      @click="actions.reload(users.more)"
      >更多用户</Button
    >
  </AccountActions>
  <CodeReveal v-if="issued && !actions.pending" v-bind="issued" @close="issued = undefined" />
</template>
