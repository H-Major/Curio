import { onScopeDispose, ref, shallowRef, watch } from 'vue';
import { officialURL, matchesCallback } from '@/lib/personal';
import type { PersonalClient } from '@/stores/auth';
import type { LoginTransaction, PersonalPage } from '@/types/api';
import { useAuthStore } from '@/stores/auth';
import { authMessage } from '@/lib/authForms';
import type { LoginWindow } from './loginWindow';

/** Login material lives only in this mounted panel, never in a Store or a route. */
export function useSubscription(client: PersonalClient, reload: () => void) {
  const auth = useAuthStore();
  const current = shallowRef<LoginTransaction>();
  const busy = ref(false);
  const message = ref('');
  const code = ref<HTMLInputElement>();
  const browser = ref(false);
  let popup: LoginWindow | undefined;
  let disposed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let expiry: ReturnType<typeof setTimeout> | undefined;
  let deadline = 0;
  let generation = 0;
  let polling = false;

  function clear() {
    popup?.();
    popup = undefined;
    browser.value = false;
    generation++;
    clearTimeout(timer);
    clearTimeout(expiry);
    if (code.value) code.value.value = '';
    current.value = undefined;
    busy.value = polling = false;
  }

  function finish(text: string) {
    clear();
    message.value = text;
    reload();
  }

  function schedule() {
    clearTimeout(timer);
    if (disposed || auth.masked || !current.value || current.value.state !== 'pending') return;
    timer = setTimeout(() => void act('poll'), 2200);
  }

  function accept(page: PersonalPage, starting = false, reserved?: LoginWindow) {
    const next = page.login;
    if (disposed) {
      reserved?.();
      if (starting && next && /^[a-zA-Z0-9_-]+$/.test(next.login_id))
        void client.cancel(next.login_id).catch(() => {});
      return;
    }
    if (starting) {
      popup = reserved;
      browser.value = !!reserved && auth.view?.entry === 'local';
    }
    if (
      page.harness_id !== client.harness ||
      !next ||
      !/^[a-zA-Z0-9_-]+$/.test(next.login_id) ||
      (!starting && next.login_id !== current.value?.login_id)
    ) {
      finish('暂未确认授权状态，请查看下方的连接列表。');
      return;
    }
    if (next.state === 'complete') return finish('登录成功！可以在下方查看你的连接和可用模型。');
    if (next.state === 'failed' && next.failure_reason === 'UNSUPPORTED_REGION')
      return finish('当前网络所在地区暂不支持获取设备码，请检查运行电脑的网络或代理。');
    if (next.state === 'failed' && next.failure_reason === 'PROXY_UNAVAILABLE')
      return finish('代理连接失败，请检查启动 CurioTree 时的代理设置和代理软件。');
    if (next.state !== 'pending' && next.state !== 'ready') {
      return finish(
        next.state === 'expired' ? '授权已过期，请重新登录。' : '授权未完成，请重新登录。',
      );
    }
    const web = browser.value && !next.device_code && auth.view?.entry === 'local';
    if (next.url && !officialURL(client.harness, next.url, web)) {
      clear();
      void client.cancel(next.login_id).catch(() => {});
      message.value = '授权地址无效，已停止本次授权。';
      return;
    }
    const now = Date.now();
    deadline = Math.min(starting ? now + 300_000 : deadline, Date.parse(next.expires_at));
    if (!Number.isFinite(deadline) || deadline <= now) return finish('授权已过期，请重新登录。');
    clearTimeout(expiry);
    expiry = setTimeout(() => finish('授权已过期，请重新登录。'), deadline - now);
    current.value = next;
    message.value = '';
    if (next.url || auth.masked) {
      // A background tab cannot poll. Do not strand the user in a blank window.
      popup?.(web && next.url ? next.url : undefined);
      popup = undefined;
    }
    schedule();
  }

  async function act(action: 'poll' | 'complete' | 'cancel') {
    const target = current.value;
    if (!target || disposed || busy.value || auth.masked) return;
    const authCode = action === 'complete' ? code.value?.value.trim() : undefined;
    if (
      action === 'complete' &&
      (client.form.flow === 'callback'
        ? !authCode
        : !target.masked_identity || target.state !== 'ready')
    )
      return;
    if (authCode && !matchesCallback(client.harness, target.url, authCode)) {
      if (code.value) code.value.value = '';
      message.value = '粘贴的链接不对，请完整复制刚刚授权成功后的页面地址栏链接。';
      return;
    }
    if (Date.now() >= deadline) return finish('授权已过期，请重新登录。');
    clearTimeout(timer);
    const mark = generation;
    polling = action === 'poll';
    busy.value = true;
    message.value = '';
    try {
      if (action !== 'poll' && code.value) code.value.value = '';
      const reply =
        action === 'complete'
          ? await client.complete(target.login_id, authCode)
          : await client[action](target.login_id);
      if (disposed || mark !== generation) return;
      if (action === 'cancel') finish('已取消本次授权。');
      else accept(reply);
    } catch (err) {
      if (disposed || mark !== generation) return;
      if (action === 'poll') {
        popup?.();
        popup = undefined;
        message.value = authMessage(err, '暂时没查到授权进度，请点「刷新授权状态」。');
      } else finish(authMessage(err, '暂不确定操作是否完成，请查看连接列表。'));
    } finally {
      if (mark === generation) busy.value = polling = false;
    }
  }

  watch(
    () => auth.masked,
    (hidden) => {
      if (hidden) {
        clearTimeout(timer);
        if (code.value) code.value.value = '';
      } else if (!busy.value && !message.value) schedule();
    },
    { flush: 'sync' },
  );

  onScopeDispose(() => {
    disposed = true;
    const id = current.value?.login_id;
    // A read in flight must not prevent a best-effort cancellation when
    // leaving settings. Never duplicate a cancellation or a completion.
    const canCancel = id && !auth.masked && (!busy.value || polling);
    clear();
    if (canCancel) void client.cancel(id).catch(() => {});
  });
  return { current, busy, message, code, act, accept, browser };
}
