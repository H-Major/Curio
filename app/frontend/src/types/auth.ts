export interface SessionContext {
  entry: 'local' | 'public';
  user_access_enabled: false;
  csrf_token: string;
  setup_required?: boolean;
  local_auto?: true;
}

export interface Authenticated extends SessionContext {
  state: 'authenticated';
  user: { id: string; email: string; role: 'admin' | 'demo' };
  session: {
    id: string;
    remember: boolean;
    access_expires_at: string;
    idle_expires_at: string;
    absolute_expires_at: string;
    reauth_until: string;
  };
  permissions: Permission[];
}

export type SessionView =
  | (SessionContext & { state: 'anonymous' })
  | (SessionContext & { state: 'refresh_required'; session: { id: string } })
  | Authenticated;

export type Permission =
  | 'workspace'
  | 'demo.manage'
  | 'demo.preview'
  | 'policy.manage'
  | 'harness.manage'
  | 'audit.read'
  | 'host.manage'
  | 'host.shutdown'
  | 'host.update';

export interface NewPassword {
  password: string;
  password_confirm: string;
}

export interface LoginRequest {
  email: string;
  password: string;
  remember: boolean;
}

export type SetupRequest = NewPassword & { email: string };
export type PasswordRequest = NewPassword & { current_password?: string };
export interface AccountResult {
  state: 'active' | 'provisioning';
}

export interface DeviceSession {
  id: string;
  device: string;
  current: boolean;
  entry: SessionContext['entry'];
  created_at: string;
  last_active_at: string;
  absolute_expires_at: string;
}

export interface ListOptions {
  cursor?: string | null;
  limit?: number;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Policy {
  demo_enabled: boolean;
  revision: number;
  harnesses: { harness_id: string; enabled: boolean }[];
}

export interface AuditRecord {
  id: string;
  created_at: string;
  event: string;
  result: string;
  actor_id: string | null;
  target_id: string | null;
  request_id: string;
}

export interface Network {
  revision: number;
  public_access_enabled: boolean;
}

export interface TunnelPortStatus {
  port: number | null;
  saved_port: number | null;
  active_port: number | null;
  tunnel_active: boolean;
  env_override: boolean;
  local_port: number;
  restart_required: boolean;
}

export interface TunnelPortUpdate {
  previous: number | null;
  port: number | null;
}

export type NativeMode = { enabled: boolean; revision: number };
export type NativeListing = {
  program_changed: boolean;
  items: { id: string; origin?: string; alias: string; models: number; state: string }[];
  unsupported: number;
  components: string[];
  approval: string | null;
};

export type NativeSnapshot = { mode: NativeMode; listing: NativeListing | null };

export interface LocalConnection {
  candidate_id: string;
  name: string;
  method: 'api_key' | 'oauth';
  base_url: string | null;
  models: number;
  replace_id: string | null;
}

export interface LocalConnections {
  revision: number;
  items: LocalConnection[];
}

export interface EndpointRequest {
  harness_id: string;
  base_url: string;
}

export type Endpoint = EndpointRequest & { id: string };

export interface Endpoints {
  revision: number;
  items: Endpoint[];
}

export interface DemoPolicy {
  revision: number;
  enabled: boolean;
  state: 'off' | 'preparing' | 'ready' | 'failed';
  link_issued: boolean;
  can_copy: boolean;
  harnesses: {
    harness_id: string;
    display_name: string;
    enabled: boolean;
    selected_count: number;
    available_count: number | null;
    catalog_state: string;
  }[];
}
export interface DemoOption {
  option_id: string;
  model_label: string;
  connection_label: string;
  provider: string | null;
  selected: boolean;
  available: boolean;
  reason: string | null;
  source_tags: ('local' | 'intranet' | 'http')[] | null;
}
export interface DemoOptions {
  revision: number;
  items: DemoOption[];
  catalog: { revision: string; next_cursor: string | null; complete: boolean };
}
