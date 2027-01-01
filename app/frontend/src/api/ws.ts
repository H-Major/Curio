import type { MachineEndpoint } from '@/remote/scope';
import type {
  WsAuthMessage,
  WsAuthOk,
  WsClientMessage,
  WsConnectionState,
  WsProof,
  WsServerEvent,
} from '@/types/ws';

export type WsEventListener = (event: WsServerEvent) => void;
export type WsStateListener = (state: WsConnectionState) => void;

export interface WsAccess {
  current(): WsProof | null;
  revalidate(code: number, previous: WsProof): Promise<boolean>;
  libraryChanged(): void;
}

export interface CurioWsClient {
  acknowledgeRestart?(id: string, safe: boolean): void;
  connect(): void;
  disconnect(): void;
  reconnect(): void;
  subscribe(branchIds: string[]): void;
  unsubscribe(branchIds: string[]): void;
  setSubscriptions(branchIds: string[]): void;
  setViewing(branchIds: string[]): void;
  onEvent(listener: WsEventListener): () => void;
  onStateChange(listener: WsStateListener): () => void;
  getState(): WsConnectionState;
}

export class RealWsClient implements CurioWsClient {
  private socket: WebSocket | null = null;
  private state: WsConnectionState = 'disconnected';
  private readonly desiredBranches = new Set<string>();
  private readonly eventListeners = new Set<WsEventListener>();
  private readonly stateListeners = new Set<WsStateListener>();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private authTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempt = 0;
  private queueSupported = false;
  private viewingSupported = false;
  private proof: WsProof | null = null;

  constructor(private readonly access: WsAccess, private readonly endpoint?: MachineEndpoint) {}

  getState(): WsConnectionState {
    return this.state;
  }

  private setState(next: WsConnectionState) {
    if (this.state === next) return;
    this.state = next;
    for (const listener of this.stateListeners) {
      listener(next);
    }
  }

  acknowledgeRestart(id: string, safe: boolean) {
    if (this.socket && this.active(this.socket) && this.socket.readyState === WebSocket.OPEN)
      this.socket.send(JSON.stringify({ type: 'service.restart_ack', request_id: id, safe }));
  }

  connect(): void {
    const proof = this.access.current();
    const { protocol, hostname, host } = window.location;
    const localHttp = protocol === 'http:' && ['localhost', 'curio-dev.localhost'].includes(hostname);
    if (protocol !== 'https:' && !localHttp) return this.disconnect();
    if (!proof?.csrf_token || !proof.library_id || !proof.session_id) return this.disconnect();
    if (this.proof && !this.current()) this.disconnect();
    if (this.socket || this.reconnectTimer) return;
    this.proof = { ...proof };
    this.setState(this.reconnectAttempt > 0 ? 'reconnecting' : 'connecting');
    const ws = new WebSocket(`${localHttp ? 'ws' : 'wss'}://${host}${this.endpoint?.base ?? "/api/v1"}/ws`);
    this.socket = ws;

    ws.onopen = () => {
      if (!this.active(ws)) return;
      const hello: WsAuthMessage = { type: 'auth', ...proof, ...(this.endpoint && {view_id:this.endpoint.view, machine_activity:1}) };
      this.authTimer = setTimeout(() => {
        if (this.socket !== ws) return;
        this.detach();
        this.scheduleReconnect(1006, proof);
      }, 5000);
      ws.send(JSON.stringify(hello));
    };

    ws.onmessage = (evt) => {
      if (!this.active(ws)) return;
      let parsed: WsAuthOk | WsServerEvent;
      try {
        parsed = JSON.parse(String(evt.data));
      } catch {
        return this.disconnect();
      }
      if (!parsed || typeof parsed.type !== 'string') return this.disconnect();
      if (this.state !== 'connected') {
        if (this.authTimer === null || parsed.type !== 'auth.ok') return this.disconnect();
        if (parsed.library_id !== proof.library_id) return this.changed();
        this.clearAuthTimer();
        this.queueSupported = parsed.question_queue === 1;
        this.viewingSupported = parsed.branch_viewing === 1;
        this.reconnectAttempt = 0;
        this.setState('connected');
        if (this.desiredBranches.size > 0)
          this.send({ type: 'subscribe', branch_ids: Array.from(this.desiredBranches) });
        return;
      }
      if (parsed.type === 'auth.ok') return this.disconnect();
      if ('library_id' in parsed && parsed.library_id !== proof.library_id) return this.changed();
      if(this.endpoint && parsed.type === 'machine.activity'){
        const event = parsed;
        if(!this.endpoint.activity.value || event.revision >= this.endpoint.activity.value.revision)
          this.endpoint.activity.value = event;
        return;
      }
      if (parsed.type !== 'branch.unread' && 'branch_id' in parsed && !this.desiredBranches.has(parsed.branch_id)) return;
      if (parsed.type === 'timeline.batch' && !this.desiredBranches.has(parsed.head?.branch_id))
        return;
      if (parsed.type === 'subscribed') {
        if (!Array.isArray(parsed.branch_ids)) return this.disconnect();
        parsed.branch_ids = parsed.branch_ids.filter((id) => this.desiredBranches.has(id));
      }
      for (const listener of this.eventListeners) listener(parsed);
    };

    ws.onerror = () => {
      // onclose 会紧随触发重连
    };

    ws.onclose = (event) => {
      if (this.socket !== ws) return;
      this.socket = null;
      this.clearAuthTimer();
      if (!this.current()) return this.disconnect();
      if (event.code === 4409) return this.changed();
      if (event.code === 4403) {
        this.disconnect();
        void this.access.revalidate(4403, proof).catch(() => {});
        return;
      }
      this.scheduleReconnect(event.code, proof);
    };
  }

  private current(): boolean {
    const next = this.access.current();
    return Boolean(
      this.proof &&
      next &&
      next.session_id === this.proof.session_id &&
      next.library_id === this.proof.library_id &&
      next.csrf_token === this.proof.csrf_token,
    );
  }

  private active(socket: WebSocket): boolean {
    if (this.socket !== socket) return false;
    if (this.current()) return true;
    this.disconnect();
    return false;
  }

  private changed() {
    this.disconnect();
    this.access.libraryChanged();
  }

  private detach() {
    this.clearAuthTimer();
    this.clearReconnectTimer();
    const old = this.socket;
    this.socket = null;
    old?.close();
  }

  disconnect(): void {
    this.detach();
    this.proof = null;
    this.desiredBranches.clear();
    this.reconnectAttempt = 0;
    this.setState('disconnected');
  }

  reconnect(): void {
    if (!this.proof) return this.connect();
    if (!this.current()) return this.disconnect();
    this.detach();
    this.scheduleReconnect(0, this.proof, 0);
  }

  subscribe(branchIds: string[]): void {
    const added: string[] = [];
    for (const id of branchIds) {
      if (id && !this.desiredBranches.has(id)) {
        this.desiredBranches.add(id);
        added.push(id);
      }
    }
    if (added.length > 0 && this.state === 'connected') {
      this.send({ type: 'subscribe', branch_ids: added });
    }
  }

  unsubscribe(branchIds: string[]): void {
    const removed: string[] = [];
    for (const id of branchIds) {
      if (this.desiredBranches.delete(id)) {
        removed.push(id);
      }
    }
    if (removed.length > 0 && this.state === 'connected') {
      this.send({ type: 'unsubscribe', branch_ids: removed });
    }
  }

  setViewing(branchIds: string[]): void {
    if (this.viewingSupported) this.send({ type: 'branch.viewing', branch_ids: branchIds });
  }

  setSubscriptions(branchIds: string[]): void {
    const next = new Set(branchIds.filter(Boolean));
    const toAdd: string[] = [];
    const toRemove: string[] = [];

    for (const id of next) {
      if (!this.desiredBranches.has(id)) {
        toAdd.push(id);
      }
    }
    for (const id of this.desiredBranches) {
      if (!next.has(id)) {
        toRemove.push(id);
      }
    }

    if (toRemove.length > 0) this.unsubscribe(toRemove);
    if (toAdd.length > 0) this.subscribe(toAdd);
  }

  onEvent(listener: WsEventListener): () => void {
    this.eventListeners.add(listener);
    return () => this.eventListeners.delete(listener);
  }

  onStateChange(listener: WsStateListener): () => void {
    this.stateListeners.add(listener);
    return () => this.stateListeners.delete(listener);
  }

  private send(msg: WsClientMessage) {
    if (
      this.socket &&
      this.state === 'connected' &&
      this.active(this.socket) &&
      this.socket.readyState === WebSocket.OPEN
    ) {
      if (msg.type === 'subscribe' && this.queueSupported) msg.question_queue = 1;
      this.socket.send(JSON.stringify(msg));
    }
  }

  private scheduleReconnect(
    code: number,
    proof: WsProof,
    delay = Math.min(8000, 600 * 2 ** this.reconnectAttempt),
  ) {
    this.setState('reconnecting');
    this.reconnectAttempt += 1;
    const timer = setTimeout(async () => {
      if (!this.current()) return this.disconnect();
      try {
        const allowed = await this.access.revalidate(code, proof);
        if (this.reconnectTimer !== timer) return;
        this.reconnectTimer = null;
        if (!allowed || !this.current()) return this.disconnect();
        this.connect();
      } catch {
        if (this.reconnectTimer === timer) this.scheduleReconnect(code, proof);
      }
    }, delay);
    this.reconnectTimer = timer;
  }

  private clearAuthTimer() {
    if (this.authTimer !== null) clearTimeout(this.authTimer);
    this.authTimer = null;
  }

  private clearReconnectTimer() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }
}
