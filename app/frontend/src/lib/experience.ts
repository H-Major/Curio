import { reactive, type InjectionKey } from 'vue';
import { IdentityClient } from '@/api/auth';
import { ApiError } from '@/api/errors';
import type { Authenticated } from '@/types/auth';

export const experienceKey: InjectionKey<Experience> = Symbol('experience');
type Intent = { intent_id: string; expires_at: string };
type Experience = { busy: boolean; message: string; enter(): Promise<void>; dispose(): void };

// An ordinary visit, including /#preview, never looks up a session.
export function experience(open: (session: Authenticated) => void, client = new IdentityClient()) {
  const fragment = location.hash;
  const fromLink = fragment.startsWith('#demo=');
  let intent: Intent | undefined = history.state?.demoIntent;
  if (!fromLink && !intent) return;
  const clean = () =>
    history.replaceState({ current: '/', position: history.state?.position ?? 0 }, '', '/');
  let key = '';
  if (fromLink) {
    intent = undefined;
    clean();
    if (/^#demo=[A-Za-z0-9._-]{1,512}$/.test(fragment)) key = fragment.slice(6);
  }
  const invalid = '体验链接已失效或体验已关闭，请联系分享者。';
  let disposed = false;
  function dispose() {
    disposed = true;
    key = '';
    window.removeEventListener('hashchange', remember);
  }
  const state = reactive<Experience>({ busy: false, message: '', enter, dispose });
  const remember = () => {
    if (!disposed && intent && !location.hash.startsWith('#demo='))
      history.replaceState({ ...history.state, demoIntent: intent }, '');
  };
  window.addEventListener('hashchange', remember);
  let pending: Promise<void> | undefined;
  async function observe() {
    const view = await client.check();
    return view.state === 'refresh_required' ? client.refresh() : view;
  }
  async function prepare() {
    await observe();
    if (disposed) return;
    if (!intent) {
      if (!key) {
        state.message = invalid;
        return;
      }
      intent = await client.prepareDemo(key);
      key = '';
      remember();
    }
  }
  async function enter() {
    if (state.busy) return;
    state.busy = true;
    state.message = '';
    try {
      await pending;
      if (!intent) await prepare();
      if (!intent || disposed) return;
      let view = client.view;
      if (
        !view ||
        view.state === 'refresh_required' ||
        (view.state === 'authenticated' && Date.parse(view.session.access_expires_at) <= Date.now())
      )
        view = await observe();
      const switching = view.state === 'authenticated' && view.user.role !== 'demo';
      if (
        switching &&
        !window.confirm(
          '你在这个浏览器里已经登录了 Curio。进入共享体验区会让同一浏览器的其他 Curio 页面退出当前账号，确定要切换吗？',
        )
      )
        return;
      let result: Authenticated;
      try {
        result = await client.enterDemo(intent.intent_id, switching);
      } catch (reason) {
        if (!(reason instanceof ApiError)) throw reason;
        // Do not replay a switch or issue a second session on a lost receipt.
        if (
          reason.ambiguous ||
          ['SESSION_INVALID', 'CSRF_INVALID', 'ACCESS_EXPIRED', 'STATE_CONFLICT'].includes(
            reason.code,
          )
        ) {
          const current = await observe();
          if (reason.ambiguous && current.state === 'authenticated' && current.user.role === 'demo')
            result = current;
          else if (reason.code === 'CSRF_INVALID' && current.state === 'anonymous' && !switching)
            result = await client.enterDemo(intent.intent_id, false);
          else {
            state.message = '登录状态已变化，请再次点击「立即体验Curio」。';
            return;
          }
        } else throw reason;
      }
      if (disposed) return;
      intent = undefined;
      clean();
      open(result);
    } catch (reason) {
      state.message =
        reason instanceof ApiError && reason.code === 'DEMO_UNAVAILABLE'
          ? invalid
          : '暂时无法进入，请再次点击「立即体验Curio」。';
    } finally {
      state.busy = false;
    }
  }
  pending = prepare().catch((reason) => {
    if (reason instanceof ApiError && reason.code === 'DEMO_UNAVAILABLE') state.message = invalid;
  });
  return state;
}
