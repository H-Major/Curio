import { onScopeDispose, ref, shallowRef, watch } from 'vue';
import { officialURL, matchesCallback } from '@/lib/personal';
import type { PersonalClient } from '@/stores/auth';
import type { LoginTransaction, PersonalPage } from '@/types/api';
import { useAuthStore } from '@/stores/auth';
import { authMessage } from '@/lib/authForms';

/** Login material lives only in this mounted panel, never in a Store or a route. */
export function useSubscription(client: PersonalClient, reload: () => void) {
  const auth = useAuthStore();
  const current = shallowRef<LoginTransaction>();
  const busy = ref(false);
  const message = ref('');
  const code = ref<HTMLInputElement>();
  let disposed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let expiry: ReturnType<typeof setTimeout> | undefined;
  let deadline = 0;
  let generation = 0;
  let polling = false;

  function clear() {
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

  function accept(page: PersonalPage, starting = false) {
    const next = page.login;
    if (disposed) {
      if (starting && next && /^[a-zA-Z0-9_-]+$/.test(next.login_id))
        void client.cancel(next.login_id).catch(() => {});
      return;
    }
    if (
      page.harness_id !== client.harness ||
      !next ||
      !/^[a-zA-Z0-9_-]+$/.test(next.login_id) ||
      (!starting && next.login_id !== current.value?.login_id)
    ) {
      finish('授权状态不明，请核对连接列表。');
      return;
    }
    if (next.state === 'complete') return finish('授权已完成，请核对连接及可用模型。');
    if (next.state === 'failed' && next.failure_reason === 'UNSUPPORTED_REGION')
      return finish('服务商将 CurioTree 服务器的网络出口识别为不支持的地区，未发放设备码。');
    if (next.state === 'failed' && next.failure_reason === 'PROXY_UNAVAILABLE')
      return finish('无法通过代理连接授权服务。请检查启动 CurioTree 的终端代理设置和代理服务。');
    if (next.state !== 'pending' && next.state !== 'ready') {
      return finish(
        next.state === 'expired' ? '授权已过期，请重新登录。' : '授权未完成，请重新登录。',
      );
    }
    if (next.url && !officialURL(client.harness, next.url)) {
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
      message.value = '链接与本次授权不匹配，请粘贴刚才收到的完整回调链接。';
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
      if (action === 'poll') message.value = authMessage(err, '暂时无法核对授权，请手动刷新状态。');
      else finish(authMessage(err, '本次操作结果不明，请核对连接列表。'));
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
  return { current, busy, message, code, act, accept };
}
