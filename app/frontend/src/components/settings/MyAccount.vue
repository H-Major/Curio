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
const stopping = ref(false);
const form = ref(false);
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
  password.value = confirm.value = '';
  errors.value = [];
  form.value = false;
}
onScopeDispose(clear);
async function change() {
  errors.value = [
    passwordError(password.value, props.view.user.email),
    confirmationError(password.value, confirm.value),
  ];
  const first = errors.value.findIndex(Boolean);
  if (first >= 0) {
    await nextTick();
    document.getElementById('account-password-' + (first + 1))?.focus();
    return;
  }
  await actions.ask({
    title: '确认修改密码',
    target: props.view.user.email,
    description: warning,
    cancel: clear,
    async submit() {
      try {
        await auth.client.changePassword({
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
    title: all ? '退出全部设备' : '退出 Curio',
    target: props.view.user.email,
    description: all
      ? '所有设备都会退出登录，正在生成的回答也会停止。'
      : '只退出当前设备。正在生成的回答会继续完成。',
    submit: () => (all ? auth.client.logoutAll() : auth.logout()),
  });
}
const shutdownWarning =
  '停止后，本机桌面窗口、浏览器和远程访问都会断开，正在生成的回答与运行中的终端也会中止。下次点击桌面图标可重新启动。';
function shutdown() {
  if (stopping.value) return;
  void actions.ask({
    title: '确认停止本机服务',
    target: '本机服务',
    description: shutdownWarning,
    danger: true,
    reloadAfterSubmit: false,
    async submit() {
      await auth.client.shutdownHost();
      stopping.value = true;
    },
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
      >Curio 账号与各个 Harness 的连接相互独立，退出 Curio 不会断开你配置的 AI 账号或 API
      Key。</template
    >
    <div class="record">
      <div>
        <h3 class="font-medium">{{ view.user.email }}</h3>
        <p class="meta">
          管理员 ·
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
          ><LogOut :size="15" />退出 Curio</Button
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
        id="account-password-1"
        v-model="password"
        label="新密码"
        autocomplete="new-password"
        :error="errors[0]"
        :hint="passwordHint('change')"
      />
      <PasswordField
        id="account-password-2"
        v-model="confirm"
        label="确认新密码"
        autocomplete="new-password"
        :error="errors[1]"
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
    <section v-if="view.permissions.includes('host.shutdown')" class="record">
      <div>
        <h3 class="font-medium">本机服务</h3>
        <p class="meta">{{ shutdownWarning }}</p>
        <p v-if="stopping" class="meta" role="status">本机服务正在停止，可以关闭此页面。</p>
      </div>
      <Button variant="destructiveOutline" :disabled="actions.busy || stopping" @click="shutdown"
        >停止本机服务</Button
      >
    </section>
  </AccountActions>
</template>
