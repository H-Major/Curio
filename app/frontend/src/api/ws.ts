import type { WsClientMessage, WsConnectionState, WsServerEvent } from '@/types/ws';

export type WsEventListener = (event: WsServerEvent) => void;
export type WsStateListener = (state: WsConnectionState) => void;

export interface CurioWsClient {
  connect(): void;
  disconnect(): void;
  reconnect(): void;
  subscribe(branchIds: string[]): void;
  unsubscribe(branchIds: string[]): void;
  setSubscriptions(branchIds: string[]): void;
  onEvent(listener: WsEventListener): () => void;
  onStateChange(listener: WsStateListener): () => void;
  getState(): WsConnectionState;
}

function resolveWsUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim();
  if (configured) {
    const base = configured.replace(/\/+$/, '');
    if (base.startsWith('http://')) {
      return `${base.replace('http://', 'ws://')}/ws`;
    }
    if (base.startsWith('https://')) {
      return `${base.replace('https://', 'wss://')}/ws`;
    }
    return `${base}/ws`;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/api/v1/ws`;
}

export class RealWsClient implements CurioWsClient {
  private socket: WebSocket | null = null;
  private state: WsConnectionState = 'disconnected';
  private readonly desiredBranches = new Set<string>();
  private readonly eventListeners = new Set<WsEventListener>();
  private readonly stateListeners = new Set<WsStateListener>();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempt = 0;
  private manualDisconnect = false;

  constructor(private readonly refreshSession?: () => Promise<void>) {}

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

  connect(): void {
    this.manualDisconnect = false;
    if (
      this.socket &&
      (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }
    this.clearReconnectTimer();
    this.setState(this.reconnectAttempt > 0 ? 'reconnecting' : 'connecting');

    const url = resolveWsUrl();
    const ws = new WebSocket(url);
    this.socket = ws;

    ws.onopen = () => {
      if (this.socket !== ws) return;
      this.reconnectAttempt = 0;
      this.setState('connected');
      if (this.desiredBranches.size > 0) {
        this.send({ type: 'subscribe', branch_ids: Array.from(this.desiredBranches) });
      }
    };

    ws.onmessage = (evt) => {
      if (this.socket !== ws) return;
      try {
        const parsed = JSON.parse(String(evt.data)) as WsServerEvent;
        for (const listener of this.eventListeners) {
          listener(parsed);
        }
      } catch {
        // 忽略非法 JSON 帧
      }
    };

    ws.onerror = () => {
      // onclose 会紧随触发重连
    };

    ws.onclose = () => {
      if (this.socket !== ws) return;
      this.socket = null;
      if (this.manualDisconnect) {
        this.setState('disconnected');
        return;
      }
      this.scheduleReconnect();
    };
  }

  disconnect(): void {
    this.manualDisconnect = true;
    this.clearReconnectTimer();
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
    this.setState('disconnected');
  }

  reconnect(): void {
    this.disconnect();
    this.reconnectAttempt = 0;
    this.connect();
  }

  subscribe(branchIds: string[]): void {
    const added: string[] = [];
    for (const id of branchIds) {
      if (id && !this.desiredBranches.has(id)) {
        this.desiredBranches.add(id);
        added.push(id);
      }
    }
    if (added.length > 0 && this.socket?.readyState === WebSocket.OPEN) {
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
    if (removed.length > 0 && this.socket?.readyState === WebSocket.OPEN) {
      this.send({ type: 'unsubscribe', branch_ids: removed });
    }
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
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(msg));
    }
  }

  private scheduleReconnect() {
    this.setState('reconnecting');
    const delay = Math.min(8000, 600 * 2 ** this.reconnectAttempt);
    this.reconnectAttempt += 1;
    const timer = setTimeout(async () => {
      // A full restart rotates the HttpOnly cookie. Revalidate the library before
      // resubscribing, and ignore this attempt if another connection replaced it.
      try {
        await this.refreshSession?.();
        if (this.reconnectTimer === timer) this.connect();
      } catch {
        if (this.reconnectTimer === timer) this.scheduleReconnect();
      }
    }, delay);
    this.reconnectTimer = timer;
  }

  private clearReconnectTimer() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }
}
