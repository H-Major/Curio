<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import Dialog from '@/components/ui/Dialog.vue';
import Button from '@/components/ui/Button.vue';
import { useAuthStore } from '@/stores/auth';
import { authMessage } from '@/lib/authForms';
import { provideReauth } from '@/composables/useReauth';
import PasswordField from './PasswordField.vue';

const auth = useAuthStore();
const pending = shallowRef<{
  action: string;
  target?: string;
  session: string;
  resolve: (answer: boolean) => void;
}>();
const password = ref('');
const problem = ref('');
const busy = ref(false);

provideReauth(async (action, target, force) => {
  const view = auth.view;
  if (pending.value || auth.masked || view?.state !== 'authenticated') return false;
  if (view.user.role === 'admin') return true;
  if (!force && Date.parse(view.session.reauth_until) > Date.now() + 1000) return true;
  return new Promise((resolve) => {
    pending.value = { action, target, session: view.session.id, resolve };
    void nextTick(() => document.getElementById('reauth-password')?.focus());
  });
});
function finish(accepted: boolean) {
  const request = pending.value;
  pending.value = undefined;
  password.value = problem.value = '';
  busy.value = false;
  request?.resolve(accepted);
}
watch(
  () => auth.view,
  (view) => {
    if (
      pending.value &&
      (!view || view.state === 'anonymous' || view.session.id !== pending.value.session)
    )
      finish(false);
  },
);
onBeforeUnmount(() => finish(false));

async function submit() {
  const request = pending.value;
  if (busy.value || !password.value || !request || auth.masked) return;
  busy.value = true;
  problem.value = '';
  try {
    const next = await auth.client.reauth(password.value);
    if (request === pending.value) finish(next.session.id === request.session && !auth.masked);
  } catch (err) {
    if (request !== pending.value) return;
    password.value = '';
    busy.value = false;
    problem.value = authMessage(err, '暂时无法验证密码，请检查网络或刷新后重试。');
    await nextTick();
    document.getElementById('reauth-password')?.focus();
  }
}
</script>

<template>
  <slot />
  <Dialog
    v-if="pending"
    :open="true"
    title="验证当前密码"
    max-width-class="max-w-sm"
    :prevent-close="busy"
    @close="finish(false)"
  >
    <form
      method="post"
      class="space-y-4"
      @submit.prevent="submit"
      @keydown.enter="($event.isComposing || $event.keyCode === 229) && $event.preventDefault()"
    >
      <p class="text-sm break-words">
        即将{{ pending.action
        }}<span v-if="pending.target">（{{ pending.target }}）</span
        >。为了账号安全，请先输入当前密码，验证通过后还需再次确认才会执行。
      </p>
      <PasswordField
        id="reauth-password"
        v-model="password"
        label="当前密码"
        autocomplete="current-password"
        :error="problem"
        :disabled="busy"
      />
      <div class="flex justify-end gap-3">
        <Button class="min-h-11" variant="outline" :disabled="busy" @click="finish(false)"
          >取消</Button
        >
        <Button class="min-h-11" type="submit" :disabled="busy">{{
          busy ? '验证中…' : '验证密码'
        }}</Button>
      </div>
    </form>
  </Dialog>
</template>
