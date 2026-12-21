<script setup lang="ts">
import { ref, onScopeDispose, nextTick } from 'vue';
import { LogOut, KeyRound } from 'lucide-vue-next';
import PasswordField from '@/components/auth/PasswordField.vue';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import { authMessage, passwordHint, passwordError, confirmationError } from '@/lib/authForms';
import { formatDateTime } from '@/lib/utils';
import { useAuthStore } from '@/stores/auth';
import type { Authenticated, DeviceSession } from '@/types/auth';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';

const props = defineProps<{ view: Authenticated }>();
const auth = useAuthStore();
const sessions = ref<DeviceSession[]>([]);
const sessionError = ref('');
const form = ref(false);
const current = ref('');
const password = ref('');
const confirm = ref('');
const errors = ref<string[]>([]);
const actions = useAccountActions(async () => {
  // A failed list must never remove the option to end the current login.
  try {
    sessions.value = (await auth.client.sessions()).items;
    sessionError.value = '';
  } catch (reason) {
    sessions.value = [];
    sessionError.value = authMessage(reason, '未能读取设备列表，请刷新。');
  }
});
const warning = '修改后所有设备都需要重新登录，正在生成的回答也会停止。';
function clear() {
  current.value = password.value = confirm.value = '';
  errors.value = [];
  form.value = false;
}
onScopeDispose(clear);
async function change() {
  errors.value = [
    props.view.user.role === 'admin' || current.value ? '' : '请输入当前密码。',
    passwordError(password.value, props.view.user.email),
    confirmationError(password.value, confirm.value),
  ];
  const first = errors.value.findIndex(Boolean);
  if (first >= 0) {
    await nextTick();
    document.getElementById('account-password-' + first)?.focus();
    return;
  }
  await actions.ask({
    title: '确认修改密码',
    target: props.view.user.email,
    description: warning,
    recent: false,
    cancel: clear,
    async submit() {
      try {
        await auth.client.changePassword({
          ...(props.view.user.role === 'admin' ? {} : { current_password: current.value }),
          password: password.value,
          password_confirm: confirm.value,
        });
      } finally {
        clear();
      }
    },
  });
}
function logout(all: boolean) {
  void actions.ask({
    title: all ? '退出全部设备' : '退出 CurioTree',
    target: props.view.user.email,
    description: all ? '所有设备都会退出登录，正在生成的回答也会停止。' : '只退出当前设备。正在生成的回答会继续完成。',
    recent: all,
    submit: () => (all ? auth.client.logoutAll() : auth.logout()),
  });
}
function revoke(device: DeviceSession) {
  void actions.ask({
    title: '下线设备',
    target: device.device + ' · ' + formatDateTime(device.created_at),
    description: '这台设备需要重新登录。正在生成的回答会继续完成。',
    submit: () => auth.client.revoke(device.id),
  });
}
</script>

<template>
  <AccountActions :actions="actions">
    <template #intro
      >CurioTree 账号与各个 Harness 的连接相互独立，退出 CurioTree 不会断开你配置的 AI 账号或 API Key。</template
    >
    <div class="record">
      <div>
        <h3 class="font-medium">{{ view.user.email }}</h3>
        <p class="meta">
          {{ view.user.role === 'admin' ? '管理员' : '普通用户' }} ·
          {{ view.session.remember ? '保持登录' : '关闭浏览器后需重新登录' }}
        </p>
      </div>
      <div class="controls">
        <Button
          variant="outline"
          :disabled="actions.busy"
          :aria-expanded="form"
          @click="form ? clear() : (form = true)"
          ><KeyRound :size="15" />修改密码</Button
        >
        <Button variant="outline" :disabled="actions.busy" @click="logout(false)"
          ><LogOut :size="15" />退出 CurioTree</Button
        >
      </div>
    </div>
    <form v-if="form" method="post" novalidate class="max-w-md space-y-4" @submit.prevent="change">
      <input
        type="text"
        class="sr-only"
        tabindex="-1"
        readonly
        autocomplete="username"
        :value="view.user.email"
        aria-label="登录邮箱"
      />
      <PasswordField
        v-if="view.user.role !== 'admin'"
        id="account-password-0"
        v-model="current"
        label="当前密码"
        autocomplete="current-password"
        :error="errors[0]"
      />
      <PasswordField
        id="account-password-1"
        v-model="password"
        label="新密码"
        autocomplete="new-password"
        :error="errors[1]"
        :hint="passwordHint"
      />
      <PasswordField
        id="account-password-2"
        v-model="confirm"
        label="确认新密码"
        autocomplete="new-password"
        :error="errors[2]"
      />
      <p class="meta">{{ warning }}</p>
      <div class="controls">
        <Button type="submit" :disabled="actions.busy">保存新密码</Button>
        <Button variant="outline" :disabled="actions.busy" @click="clear">取消</Button>
      </div>
    </form>
    <h3 class="font-medium">登录设备</h3>
    <p v-if="sessionError" role="alert" class="text-[var(--status-danger)]">{{ sessionError }}</p>
    <ul>
      <li v-for="device in sessions" :key="device.id" class="record">
        <div>
          {{ device.device }} · {{ device.entry === 'local' ? '本机' : '公网' }}
          <Badge v-if="device.current" variant="success">当前设备</Badge>
          <p class="meta">
            登录于 {{ formatDateTime(device.created_at) }} · 最后活动
            {{ formatDateTime(device.last_active_at) }}
          </p>
          <p class="meta">登录有效期至 {{ formatDateTime(device.absolute_expires_at) }}</p>
        </div>
        <Button
          v-if="!device.current"
          variant="outline"
          size="sm"
          :disabled="actions.busy"
          @click="revoke(device)"
          >下线设备</Button
        >
      </li>
    </ul>
    <div class="record">
      <p class="meta">所有设备都会退出登录，正在生成的回答也会停止。</p>
      <Button variant="destructiveOutline" :disabled="actions.busy" @click="logout(true)"
        >退出全部设备</Button
      >
    </div>
  </AccountActions>
</template>
