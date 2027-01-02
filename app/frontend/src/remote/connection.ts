import { possibleMismatch, useRelayUpgrade } from './upgrade';
import { getActivePinia } from 'pinia';
import { uiKey, useDevicePreferences } from '@/lib/devicePreferences';
import { appearance, pageAppearance } from './scope';
import {
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  shallowReactive,
  watch,
  markRaw,
  type ShallowRef,
} from 'vue';
import {
  Gateway,
  idPath,
  exchange,
  reason,
  version,
  validVersion,
  RemoteError,
  L,
  type Login,
  type NodeState,
  type Machine,
  type Link,
  type Info,
  type Usage,
  type Auth,
} from './protocol';
import { checkedBase, machineActive, type MachineEndpoint, type Activity } from './scope';
import type { Handle } from './mount';
import type { Controls } from './controller';
import type { Authenticated } from '@/types/auth';
import { useAuthStore } from '@/stores/auth';

export interface Tab {
  id: string;
  name: string;
  alias?: string;
  link?: Link;
  recovering?: boolean;
  info?: Info;
  endpoint?: MachineEndpoint;
  handle?: Handle;
  activity: ShallowRef<Activity | undefined>;
  error: string;
  busy: boolean;
  generation: number;
  retry?: number;
  polling?: boolean;
  attempts: number;
  renderer?: Link['renderer'];
  build?: string;
  projection?: string;
}

export function useMachines(
  portal: { base: string; login: Login } | undefined,
  exit: () => void,
  autoEnterSingle = true,
) {
  const auth = portal ? undefined : useAuthStore();
  const localActive = machineActive();
  const root = getActivePinia()!;
  const device = portal ? null : useDevicePreferences(root);
  const preferenceKey = portal
    ? 'curio.remote.appearance.v1.' +
      JSON.stringify([portal.login.site_id, portal.login.relay_account_id])
    : '';
  function readAppearance() {
    try {
      return device ? device.read(uiKey) : localStorage.getItem(preferenceKey);
    } catch {
      return null;
    }
  }
  const shared = appearance(readAppearance(), (prefs) => {
    try {
      if (device)
        device.write(
          uiKey,
          JSON.stringify({ ...JSON.parse(device.read(uiKey) ?? '{}'), ...prefs }),
        );
      else localStorage.setItem(preferenceKey, JSON.stringify(prefs));
    } catch {
      /* In-memory appearance remains available. */
    }
  });
  pageAppearance.set(root, shared);

  const current = ref('');
  const allDevices = ref(true);
  function setAllDevices(value: boolean) {
    allDevices.value = value;
    remember();
  }
  const machines = shallowRef<Machine[]>([]);
  const tabs = shallowReactive<Tab[]>([]);
  const state = shallowRef<NodeState>();
  const usage = ref<Usage>();
  const gate = shallowRef<Gateway>();
  const warning = ref('');
  let dead = false;
  let eventTimer: number | undefined;
  let refreshTimer: number | undefined;
  let reconnectWait = 1;
  let connected = false;
  let aliases: Record<string, string> = {};
  let storageKey = '';
  const localAuth = (): Auth => {
    const view = auth?.view;
    if (
      view?.state !== 'authenticated' ||
      view.entry !== 'local' ||
      !view.permissions.includes('host.manage')
    )
      throw new RemoteError(403, '');
    return {
      id: view.session.id,
      csrf: view.csrf_token,
      expires: view.session.absolute_expires_at,
    };
  };
  function local<T>(
    path: string,
    method = 'GET',
    body?: unknown,
    headers?: Record<string, string>,
  ) {
    return exchange<T>(L, path, localAuth(), method, body, headers);
  }
  const upgrade = useRelayUpgrade(
    () => local('/meta'),
    () => activate(''),
  );
  // Only a foreground connection attempt may initiate a diagnosis.
  let attempt: Tab | undefined;
  let deadline: number | undefined;
  let signalTimer: number | undefined;
  let sequence = 0;
  function finishAttempt() {
    clearTimeout(deadline);
    attempt = undefined;
  }
  function monitor(tab: Tab) {
    if (
      portal ||
      tab.endpoint?.available.value ||
      auth?.view?.state !== 'authenticated' ||
      !auth.view.permissions.includes('host.update')
    )
      return;
    finishAttempt();
    sequence++;
    attempt = tab;
    deadline = window.setTimeout(() => {
      if (tab.link?.state === 'waiting') return;
      tab.error = '远程连接超时，请重试。';
      void diagnose(tab);
    }, 15000);
  }
  async function diagnose(tab: Tab, incompatible = false) {
    if (tab !== attempt) return;
    finishAttempt();
    const turn = sequence;
    const relay = await upgrade.lookup();
    const resolved = () =>
      turn !== sequence ||
      !tabs.includes(tab) ||
      !!tab.endpoint?.available.value ||
      tab.link?.state === 'waiting';
    upgrade.suggest(
      relay,
      incompatible,
      () => {
        if (tabs.includes(tab) && !tab.endpoint) close(tab);
      },
      resolved,
    );
  }
  function checkSignal(visible: () => boolean) {
    const g = gate.value;
    if (!g || portal || machines.value.length) return;
    clearTimeout(signalTimer);
    signalTimer = window.setTimeout(async () => {
      if (!visible() || gate.value !== g || machines.value.length) return;
      const result = await list(g);
      if (!visible() || gate.value !== g || result?.signal_ready !== false || machines.value.length)
        return;
      warning.value = '暂时无法连接中转站。';
      const relay = await upgrade.lookup();
      upgrade.suggest(
        relay,
        false,
        undefined,
        () => !visible() || gate.value !== g || !!machines.value.length || !warning.value,
      );
    }, 4000);
  }
  function remember() {
    if (!storageKey) return;
    try {
      localStorage.setItem(
        storageKey,
        JSON.stringify({
          ordered_machine_ids: tabs.map((t) => t.id),
          active_machine_id: current.value,
          all_devices: allDevices.value,
          aliases,
        }),
      );
    } catch {
      /* Storage is optional. */
    }
  }
  function activate(id: string) {
    current.value = id;
    localActive.value = !id;
    for (const tab of tabs)
      if (tab.endpoint) {
        tab.endpoint.active.value = tab.id === id;
        tab.handle?.setActive(tab.id === id);
      }
    remember();
  }
  function dispose(tab: Tab, clear = false) {
    if (tab === attempt) finishAttempt();
    clearTimeout(tab.retry);
    tab.retry = undefined;
    tab.generation++;
    tab.busy = false;
    const endpoint = tab.endpoint;
    tab.endpoint = undefined;
    tab.handle?.dispose();
    tab.handle = undefined;
    if (endpoint && clear) {
      try {
        const prefix =
          'curio.remote.command.v1.' + JSON.stringify(endpoint.namespace).slice(0, -1) + ',';
        for (let i = sessionStorage.length - 1; i >= 0; i--) {
          const key = sessionStorage.key(i);
          if (key?.startsWith(prefix)) sessionStorage.removeItem(key);
        }
      } catch {
        /* unavailable */
      }
    }
    tab.activity.value = undefined;
    tab.info = undefined;
  }
  function close(tab: Tab, force = false) {
    const at = tabs.indexOf(tab);
    if (at < 0) return;
    if (
      !force &&
      tab.handle?.dirty?.() &&
      !window.confirm('关闭「' + tab.name + '」将丢失未保存的编辑或上传。确定关闭？')
    )
      return;
    tabs.splice(at, 1);
    if (tab.link?.link_id) void gate.value?.release(tab.link.link_id);
    dispose(tab, true);
    if (current.value === tab.id) activate(tabs[at]?.id ?? tabs[at - 1]?.id ?? '');
    else remember();
  }
  function stop(clear: boolean) {
    sequence++;
    finishAttempt();
    clearTimeout(signalTimer);
    warning.value = '';
    upgrade.request.value = undefined;
    clearTimeout(eventTimer);
    clearTimeout(refreshTimer);
    gate.value?.lifetime.abort();
    gate.value = undefined;
    connected = false;
    machines.value = [];
    usage.value = undefined;
    for (const tab of tabs.splice(0)) dispose(tab, clear);
    if (clear && storageKey)
      try {
        localStorage.removeItem(storageKey);
      } catch {
        /* optional */
      }
    storageKey = '';
    aliases = {};
    current.value = '';
    localActive.value = true;
  }
  function retired(g: Gateway) {
    if (g !== gate.value) return;
    stop(true);
    if (portal) exit();
    else void refresh().catch(() => {});
  }
  function offline(tab: Tab, now = false) {
    if (!tabs.includes(tab)) return;
    if (tab.endpoint) {
      tab.endpoint.available.value = false;
      tab.handle?.available?.(false);
    }
    if (tab.link) tab.link = { ...tab.link, state: 'offline' };
    clearTimeout(tab.retry);
    tab.retry = window.setTimeout(
      () => {
        tab.retry = undefined;
        if (!tabs.includes(tab)) return;
        if (tab.busy) {
          offline(tab);
          return;
        }
        tab.link = undefined;
        void start(tab);
      },
      now ? 0 : Math.min(30000, 1000 * 2 ** Math.min(5, tab.attempts++)),
    );
  }
  function applyLink(tab: Tab, link: Link) {
    if (
      !gate.value ||
      link.machine_id !== tab.id ||
      link.view_id !== gate.value.view ||
      !link.link_id
    )
      return;
    if (tab.link && tab.link.link_id !== link.link_id) return;
    if ((link.path_epoch ?? 1) < (tab.link?.path_epoch ?? 1)) return;
    if (link.state === 'closed') {
      close(tab, true);
      return;
    }
    // Keep the reported recovery phase for display while offline() schedules retries.
    tab.recovering = link.state === 'reconnecting';
    const queued = tab.link?.state === 'waiting';
    tab.link = link;
    if (tab === attempt && queued && ['connecting', 'ready'].includes(link.state)) monitor(tab);
    if (tab === attempt) {
      if (link.state === 'incompatible') {
        const peer = link.peer_version?.api_protocol_major;
        if (peer && peer > version.api_protocol_major) void diagnose(tab, true);
        else finishAttempt();
      } else if (link.state === 'waiting') clearTimeout(deadline);
      else if (link.state === 'offline' || link.state === 'reconnecting') {
        if (link.error === 'SIGNAL_UNAVAILABLE') void diagnose(tab);
        else finishAttempt();
      }
    }
    if (link.state === 'offline' || link.state === 'reconnecting') offline(tab);
    else if (link.state === 'ready') {
      clearTimeout(tab.retry);
      tab.retry = undefined;
    }
  }
  function handleError(g: Gateway, tab: Tab, err: unknown) {
    if (g !== gate.value || !tabs.includes(tab)) return;
    if (tab === attempt) {
      if (possibleMismatch(err))
        void diagnose(tab, err instanceof RemoteError && err.code === 'WIRE_INCOMPATIBLE');
      else finishAttempt();
    }
    if (err instanceof RemoteError) {
      if (err.status === 401) {
        retired(g);
        return;
      }
      if (err.status === 403) {
        close(tab, true);
        return;
      }
      if (err.code === 'LIBRARY_CHANGED') {
        reset(tab);
        return;
      }
      if (
        ['LINK_GONE', 'HOST_UNAVAILABLE', 'BUSY', 'SIGNAL_UNAVAILABLE'].includes(err.code) ||
        err.status === 410 ||
        err.status >= 500
      )
        offline(tab);
    }
    if (!(err instanceof RemoteError)) offline(tab);
    tab.error = reason(err);
  }
  function reset(tab: Tab) {
    const id = tab.link?.link_id;
    if (!id) return;
    dispose(tab, true);
    tab.link = undefined;
    const at = tab.generation;
    void gate.value?.release(id).then(() => {
      if (tab.generation === at) void start(tab);
    });
  }
  async function start(tab: Tab) {
    const g = gate.value;
    if (!g || tab.busy || !tabs.includes(tab)) return;
    const epoch = tab.generation;
    const live = () => gate.value === g && tab.generation === epoch;
    tab.busy = true;
    tab.error = '';
    try {
      let link = tab.link;
      if (!link) {
        link = await g.call<Link>('/links', 'POST', {
          view_id: g.view,
          machine_id: tab.id,
          version,
        });
        if (!live()) {
          if (link?.link_id) void g.release(link.link_id);
          return;
        }
        if (link.machine_id !== tab.id || link.view_id !== g.view || !link.link_id)
          throw new Error('连接与目标不匹配');
        applyLink(tab, link);
        // A ready event can race the POST response before the link ID is known.
        if (link.state === 'connecting')
          window.setTimeout(() => {
            if (live() && tab.link === link) void poll(tab);
          }, 180);
      }
      if (!live() || tab.link?.state !== 'ready' || tab.endpoint?.available.value) return;
      const url = '/links/' + idPath(link.link_id);
      const info = await g.call<Info>(url + '/workspace');
      if (!live() || tab.link?.state !== 'ready') return;
      if (
        !info.library_id ||
        !info.user?.id ||
        !info.permissions?.includes('workspace') ||
        (info.machine && info.machine.machine_id !== tab.id)
      )
        throw new Error('工作区信息不完整');
      if (link.peer_version && !validVersion(link.peer_version))
        throw new RemoteError(426, 'PROJECTION_INCOMPATIBLE');
      const session: Authenticated = {
        state: 'authenticated',
        entry: 'public',
        user_access_enabled: false,
        csrf_token: g.auth.csrf,
        user: info.user,
        permissions: info.permissions.filter(
          (p) => !p.startsWith('host.') && !p.startsWith('demo.'),
        ) as Authenticated['permissions'],
        session: {
          id: g.auth.id,
          remember: false,
          access_expires_at: g.auth.expires,
          idle_expires_at: g.auth.expires,
          absolute_expires_at: g.auth.expires,
          reauth_until: g.auth.expires,
        },
      };
      if (tab === attempt) finishAttempt();
      tab.error = '';
      tab.attempts = 0;
      if (tab.endpoint) {
        if (
          tab.endpoint.library !== info.library_id ||
          tab.endpoint.session.user.id !== info.user.id ||
          tab.renderer !== link.renderer ||
          (link.renderer === 'host' &&
            (tab.build !== link.build_id || tab.projection !== link.projection_id))
        ) {
          reset(tab);
          return;
        }
        tab.info = info;
        tab.activity.value = info.activity;
        tab.endpoint.base = checkedBase(g.base + url + '/api/v1');
        tab.endpoint.available.value = true;
        tab.handle?.available?.(true);
        return;
      }
      tab.renderer = link.renderer;
      tab.build = link.build_id;
      tab.projection = link.projection_id;
      tab.name = info.machine?.name || tab.name;
      tab.info = info;
      tab.activity.value = info.activity;
      tab.endpoint = markRaw({
        base: checkedBase(g.base + url + '/api/v1'),
        library: info.library_id,
        view: g.view,
        session,
        appearance: shared,
        namespace: [...g.scope, tab.id],
        activity: tab.activity,
        active: ref(current.value === tab.id),
        available: ref(true),
        revoke: () => {
          if (live()) close(tab, true);
        },
        changed: () => {
          if (live()) reset(tab);
        },
        renew: async () => {
          if (!live()) throw new DOMException('', 'AbortError');
          try {
            const current = tab.link;
            if (!current || current.state !== 'ready') return;
            const next = await g.call<Info>('/links/' + idPath(current.link_id) + '/workspace');
            if (!live()) return;
            if (next.library_id !== info.library_id || next.user?.id !== info.user.id) {
              reset(tab);
              return;
            }
            if (!tab.info || next.management_revision >= tab.info.management_revision)
              tab.info = next;
            if (
              next.activity &&
              (!tab.activity.value || next.activity.revision >= tab.activity.value.revision)
            )
              tab.activity.value = next.activity;
          } catch (err) {
            if (live()) handleError(g, tab, err);
            throw err;
          }
        },
      });
    } catch (err) {
      if (live()) handleError(g, tab, err);
    } finally {
      if (live()) tab.busy = false;
    }
  }
  async function poll(tab: Tab) {
    const g = gate.value,
      link = tab.link;
    if (!g || tab.busy || tab.polling || !link || link.state === 'incompatible') return;
    tab.polling = true;
    const epoch = tab.generation;
    try {
      const value = await g.call<Link>('/links/' + idPath(link.link_id));
      if (tab.generation !== epoch || tab.link !== link) return;
      applyLink(tab, value);
      if (tab.link?.state === 'ready' && !tab.endpoint?.available.value) void start(tab);
    } catch (err) {
      if (tab.generation === epoch) handleError(g, tab, err);
    } finally {
      tab.polling = false;
    }
  }
  function open(machine: Machine, focus = true, restoring = false) {
    if (!gate.value || !machine.machine_id) return;
    let tab = tabs.find((t) => t.id === machine.machine_id);
    if (!tab) {
      tab = shallowReactive({
        id: machine.machine_id,
        name: machine.name,
        alias: aliases[machine.machine_id],
        activity: shallowRef<Activity>(),
        error: '',
        busy: false,
        generation: 0,
        attempts: 0,
      });
      tabs.push(tab);
      if (!restoring) monitor(tab);
      void start(tab);
    } else if (!restoring && !tab.endpoint) {
      if (tab.link?.state === 'incompatible') {
        monitor(tab);
        applyLink(tab, tab.link);
      } else if (tab.error || tab.link?.state === 'offline') void action(tab, 'reconnect');
      else monitor(tab);
    }
    if (focus) activate(tab.id);
    return tab;
  }
  async function action(tab: Tab, action: 'probe' | 'reconnect') {
    if (action === 'reconnect') {
      monitor(tab);
      if (tab.link?.state === 'incompatible') return applyLink(tab, tab.link);
    }
    if (tab.retry !== undefined) return offline(tab, true);
    if (!tab.link) return start(tab);
    const g = gate.value;
    if (!g) return;
    const epoch = tab.generation;
    try {
      await g.call('/links/' + idPath(tab.link.link_id) + '/actions', 'POST', { action });
      if (tab.generation === epoch) await poll(tab);
    } catch (err) {
      if (tab.generation === epoch) handleError(g, tab, err);
    }
  }
  async function list(g: Gateway) {
    try {
      const result = await g.call<{ items: Machine[]; signal_ready?: boolean }>('/machines');
      if (g !== gate.value) return;
      machines.value = result.items ?? [];
      if (result.signal_ready !== false || machines.value.length) warning.value = '';
      return result;
    } catch (err) {
      if (g !== gate.value) return;
      if (err instanceof RemoteError && err.status === 401) retired(g);
      else warning.value = reason(err);
    }
  }
  function events(g: Gateway) {
    if (g !== gate.value) return;
    const fallback = () => {
      if (g !== gate.value) return;
      connected = false;
      eventTimer = window.setTimeout(() => events(g), reconnectWait * 1000);
      reconnectWait = Math.min(30, reconnectWait * 2);
    };
    try {
      g.events((kind, raw) => {
        if (g !== gate.value) return;
        connected = true;
        reconnectWait = 1;
        if (kind === 'snapshot') {
          const data = raw as { machines: Machine[]; links: Link[]; usage?: Usage };
          machines.value = data.machines ?? [];
          if (data.usage) usage.value = data.usage;
          for (const link of data.links ?? []) update(link);
          // A missed disconnect event may have been lost with an entire control socket.
          for (const tab of tabs)
            if (tab.link && !data.links?.some((link) => link.link_id === tab.link?.link_id))
              void poll(tab);
        }
        if (kind === 'account.closed') retired(g);
        if (kind === 'link.changed') update(raw as Link);
        if (kind === 'inbound.changed' && !portal && state.value && Array.isArray(raw))
          state.value = { ...state.value, inbound: raw as NodeState['inbound'] };
        if (kind === 'usage.changed') {
          usage.value = raw as Usage;
          warning.value = '';
        }
        if (kind === 'machine.upsert' || kind === 'machine.remove') {
          const item = raw as Machine;
          machines.value = machines.value.filter((m) => m.machine_id !== item.machine_id);
          if (kind === 'machine.upsert') {
            machines.value = [...machines.value, item];
            const tab = tabs.find((t) => t.id === item.machine_id);
            if (tab?.retry !== undefined) offline(tab, true);
          }
        }
        function update(link: Link) {
          const tab = tabs.find((t) => t.link?.link_id === link.link_id);
          if (tab) {
            applyLink(tab, link);
            if (link.state === 'ready' && !tab.endpoint?.available.value) void start(tab);
          }
        }
      }, fallback);
    } catch {
      fallback();
    }
  }
  function sync(g: Gateway) {
    if (g !== gate.value) return;
    if (!connected) void list(g);
    for (const tab of tabs)
      if (tab.retry === undefined && (!connected || (!tab.endpoint?.available.value && !tab.error)))
        void poll(tab);
    refreshTimer = window.setTimeout(
      () => sync(g),
      tabs.some((t) => t.link?.state === 'connecting') ? 750 : 5000,
    );
  }
  async function begin(g: Gateway, initial?: string) {
    gate.value = g;
    usage.value = g.account.usage;
    storageKey = 'curio.remote.v1.' + JSON.stringify(g.scope);
    let saved:
      | {
          ordered_machine_ids: string[];
          active_machine_id: string;
          all_devices?: boolean;
          aliases: Record<string, string>;
        }
      | undefined;
    try {
      saved = JSON.parse(localStorage.getItem(storageKey) ?? 'null') ?? undefined;
    } catch {
      /* Ignore malformed records. */
    }
    aliases = saved?.aliases ?? {};
    allDevices.value = !initial && saved?.all_devices !== false;
    events(g);
    await list(g);
    if (g !== gate.value) return;
    const active = initial ?? saved?.active_machine_id;
    const restored = Array.isArray(saved?.ordered_machine_ids)
      ? saved.ordered_machine_ids.filter((k) => typeof k === 'string' && /^[a-zA-Z0-9_-]+$/.test(k))
      : [];
    if (initial && !restored.includes(initial)) restored.push(initial);
    if (portal && autoEnterSingle && !saved && !initial && machines.value.length === 1)
      restored.push(machines.value[0]!.machine_id);
    const restore = (id: string) =>
      open(
        machines.value.find((m) => m.machine_id === id) ?? {
          machine_id: id,
          name: '离线电脑',
          platform: '',
        },
        false,
        true,
      );
    if (active && restored.includes(active)) restore(active);
    for (const id of restored) if (id !== active) restore(id);
    tabs.sort((a, b) => restored.indexOf(a.id) - restored.indexOf(b.id));
    if (restored.length)
      activate(active && restored.includes(active) ? active : portal ? restored[0]! : '');
    sync(g);
  }
  function replace(s: NodeState) {
    if (dead || !auth) return;
    state.value = s;
    const account = s.account;
    if (s.enabled && account?.login_id === gate.value?.account.login_id && gate.value) {
      usage.value = account?.usage;
      return;
    }
    if (gate.value) stop(true);
    if (!s.enabled || !account) return;
    const view = auth.view;
    if (view?.state !== 'authenticated') return;
    void begin(
      new Gateway(L, localAuth(), account, [
        'local',
        view.user.id,
        s.origin,
        account.site_id,
        account.relay_account_id,
      ]),
    );
  }
  async function refresh() {
    replace(await local<NodeState>('/state'));
  }
  function rename(tab: Tab, name: string) {
    tab.alias = name.trim();
    aliases[tab.id] = tab.alias;
    remember();
  }
  function move(tab: Tab, to: number) {
    const index = tabs.indexOf(tab);
    if (index < 0 || to < 0 || to >= tabs.length) return;
    tabs.splice(index, 1);
    tabs.splice(to, 0, tab);
    remember();
  }
  const node: Controls['node'] = portal
    ? undefined
    : {
        upgrade,
        checkSignal,
        warning,
        state,
        usage,
        machines,
        open,
        refresh,
        request: local,
        replace,
        gateway: () => gate.value,
      };
  onMounted(() => {
    if (portal) {
      const a = portal.login;
      void begin(
        new Gateway(portal.base, { id: a.login_id, csrf: a.csrf_token, expires: a.expires_at }, a, [
          'portal',
          null,
          location.origin,
          a.site_id,
          a.relay_account_id,
        ]),
        a.target_machine_id,
      );
    } else if (auth?.view?.entry === 'local') void refresh().catch(() => {});
  });
  if (auth)
    watch(
      () => auth.view?.csrf_token,
      (csrf) => {
        if (!csrf || !gate.value) return;
        gate.value.auth.csrf = csrf;
        for (const tab of tabs) if (tab.endpoint) tab.endpoint.session.csrf_token = csrf;
      },
    );
  function pageHidden(event: PageTransitionEvent) {
    if (event.persisted || !gate.value) return;
    const g = gate.value;
    // Installed clients release unneeded links in the view expiry handler.
    if (!portal) return;
    for (const t of tabs)
      if (t.link?.link_id)
        void fetch(g.base + '/links/' + idPath(t.link.link_id), {
          method: 'DELETE',
          mode: 'same-origin',
          credentials: 'same-origin',
          cache: 'no-store',
          redirect: 'error',
          keepalive: true,
          referrerPolicy: 'strict-origin',
          headers: {
            'X-Curio-View': g.view,
            'X-Session-Id': g.auth.id,
            'X-CSRF-Token': g.auth.csrf,
          },
        }).catch(() => {});
  }
  function resumeDirect() {
    if (portal || document.hidden || !state.value?.policy?.auto_upgrade) return;
    const g = gate.value;
    if (!g) return;
    for (const { link } of tabs) {
      if (link?.state === 'ready' && link.mode !== 'lan' && link.probe_state === 'idle')
        void g.call('/links/' + idPath(link.link_id) + '/actions', 'POST', {
          action: 'foreground',
        }).catch(() => {});
    }
  }
  document.addEventListener('visibilitychange', resumeDirect);
  window.addEventListener('pagehide', pageHidden);
  onBeforeUnmount(() => {
    document.removeEventListener('visibilitychange', resumeDirect);
    window.removeEventListener('pagehide', pageHidden);
    dead = true;
    stop(false);
  });
  return {
    state,
    gate,
    current,
    allDevices,
    setAllDevices,
    machines,
    tabs,
    usage,
    node,
    close,
    activate,
    open,
    action,
    warning,
    stop,
    rename,
    move,
  };
}
