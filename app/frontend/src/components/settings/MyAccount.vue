<script setup lang="ts">
import { computed, watch, ref, onScopeDispose, nextTick } from 'vue';
import { LogOut, KeyRound } from 'lucide-vue-next';
import PasswordField from '@/components/auth/PasswordField.vue';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import {
  authMessage,
  passwordHint,
  passwordError,
  confirmationError,
} from '@/lib/authForms';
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
const settingPassword = computed(() => !!props.view.local_auto && !!props.view.setup_required);
const current = ref('');
const password = ref('');
const confirm = ref('');
const errors = ref<string[]>([]);
const actions = useAccountActions(async () => {
  if (props.view.local_auto) return;
  // A failed list must never remove the option to end the current login.
  try {
    sessions.value = (await auth.client.sessions()).items;
    sessionError.value = '';
  } catch (reason) {
    sessions.value = [];
    sessionError.value = authMessage(reason, '未能读取设备列表，请刷新。');
  }
});
const warning = computed(() =>
  props.view.local_auto
    ? '修改后 HTTPS 设备需要重新登录，本机工作台将重新打开，正在生成的回答也会停止。'
    : '修改后所有设备都需要重新登录，正在生成的回答也会停止。',
);
function clear() {
  current.value = password.value = confirm.value = '';
  errors.value = [];
  form.value = false;
}
onScopeDispose(clear);
watch(settingPassword, clear);
async function change() {
  errors.value = [
    props.view.local_auto && !settingPassword.value && !current.value ? '请输入当前密码。' : '',
    passwordError(password.value),
    confirmationError(password.value, confirm.value),
  ];
  const first = errors.value.findIndex(Boolean);
  if (first >= 0) {
    await nextTick();
    document.getElementById('account-password-' + first)?.focus();
    return;
  }
  if (settingPassword.value) {
    await actions.run(async () => {
      await auth.client.setLocalPassword({
        password: password.value,
        password_confirm: confirm.value,
      });
      clear();
    });
    return;
  }
  await actions.ask({
    title: '确认修改密码',
    target: '本地访问密码',
    description: warning.value,
    cancel: clear,
    async submit() {
      try {
        await auth.client.changePassword({
          current_password: props.view.local_auto ? current.value : undefined,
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
    target: all ? '全部设备' : '当前设备',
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
    <template #intro>
      <template v-if="view.local_auto">
        本机 HTTP 免登录。可提前设置密码，开启 HTTPS 后使用。
      </template>
      <template v-else>
        通过 HTTPS 访问工作区时使用此密码。退出 Curio 不会断开已配置的 AI 服务。
      </template>
    </template>
    <div class="record">
      <div>
        <h3 class="font-medium">本地访问密码</h3>
        <p class="meta">
          <template v-if="view.local_auto"
            >{{ settingPassword ? '未设密码' : '已设密码' }} · 本机直接免密打开</template
          >
          <template v-else
            >{{ view.session.remember ? '保持登录' : '关闭浏览器后需重新登录' }}</template
          >
        </p>
      </div>
      <div class="controls">
        <Button
          variant="outline"
          :disabled="actions.busy"
          :aria-expanded="form"
          @click="form ? clear() : (form = true)"
          ><KeyRound :size="15" />{{ settingPassword ? '设置密码' : '修改密码' }}</Button
        >
        <Button
          v-if="!view.local_auto"
          variant="outline"
          :disabled="actions.busy"
          @click="logout(false)"
          ><LogOut :size="15" />退出 Curio</Button
        >
      </div>
    </div>
    <form v-if="form" method="post" novalidate class="max-w-md space-y-4" @submit.prevent="change">
      <PasswordField
        v-if="view.local_auto && !settingPassword"
        id="account-password-0"
        v-model="current"
        label="当前密码"
        autocomplete="current-password"
        :error="errors[0]"
      />
      <PasswordField
        id="account-password-1"
        v-model="password"
        :label="settingPassword ? '密码' : '新密码'"
        autocomplete="new-password"
        :error="errors[1]"
        :hint="passwordHint(settingPassword ? 'setup' : 'change')"
      />
      <PasswordField
        id="account-password-2"
        v-model="confirm"
        :label="settingPassword ? '确认密码' : '确认新密码'"
        autocomplete="new-password"
        :error="errors[2]"
      />
      <p v-if="!settingPassword" class="meta">{{ warning }}</p>
      <div class="controls">
        <Button type="submit" :disabled="actions.busy">{{
          settingPassword ? '保存密码' : '保存新密码'
        }}</Button>
        <Button variant="outline" :disabled="actions.busy" @click="clear">取消</Button>
      </div>
    </form>
    <template v-if="!view.local_auto">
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
    </template>
    <slot name="updates" />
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
